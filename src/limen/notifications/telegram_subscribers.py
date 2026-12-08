"""Le allerte agli iscritti al bot per comune (#838).

Non è un canale del dispatcher, di proposito: la dedup per comune e il tetto
orario delle allerte proteggono l'attenzione degli operatori, e applicati agli
iscritti farebbero perdere a chi segue Bari proprio il passaggio di Bari da
«Moderato» ad «Alto». Il passo d'allerta chiama :func:`enqueue` con le celle
sopra soglia **prima** di quelle regole; qui si sceglie, per ogni chat, i suoi
comuni al livello che ha chiesto e sopra quanto le è già stato detto nella
finestra, e si scrive un messaggio in ``telegram_outbox``. Lo spedisce il bot
nel worker (:mod:`limen.notifications.telegram_bot`), al ritmo di Telegram:
lo sweep scrive righe, non aspetta la rete.

Il testo è deterministico, come ogni allerta: niente LLM.
"""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from limen.config.settings import TelegramChannelSettings, get_settings
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.data.repos import telegram_subscriptions_repo as subs
from limen.data.repos.comune_risk import comune_tags_all
from limen.notifications.telegram_bot import (
    COMMANDS,
    HAZARD_IT,
    LEVEL_IT,
    BotCommand,
    copernicus_note,
)

log = get_logger(__name__)

_RANK: dict[str, int] = {lv.value: i for i, lv in enumerate(RiskLevel)}
_FORECAST_BASIS: dict[str, str] = {
    "landslide": "pioggia prevista",
    "flood": "pioggia e portata previste",
    "wildfire": "indice meteo degli incendi",
}


@dataclass(frozen=True, slots=True)
class ComuneAlert:
    istat_code: str
    name: str
    level: str
    #: Celle del comune per classe, dal «Moderato» in su.
    cells: Mapping[str, int]

    def cells_at_least(self, level: str) -> int:
        return sum(n for lv, n in self.cells.items() if _RANK[lv] >= _RANK[level])


def comune_alerts(
    cells: Sequence[tuple[str, RiskLevel]],
    istat_per_cella: Mapping[str, Sequence[str]],
    nomi: Mapping[str, str],
) -> list[ComuneAlert]:
    """Pure: dalle celle sopra soglia ai comuni, con la classe peggiore.

    Una cella può stare in più comuni (``cell_comune_tutte``): conta per
    ognuno.
    """
    per: dict[str, dict[str, int]] = {}
    for cell_id, level in cells:
        for code in istat_per_cella.get(cell_id, ()):
            conta = per.setdefault(code, {})
            conta[level.value] = conta.get(level.value, 0) + 1
    out = []
    for code, conta in sorted(per.items()):
        peggiore = max(conta, key=lambda lv: _RANK[lv])
        out.append(ComuneAlert(code, nomi.get(code, code), peggiore, conta))
    return out


def for_chat(
    alerts: Sequence[ComuneAlert],
    codes: Sequence[str],
    min_level: str,
    delivered: Mapping[str, str],
) -> list[ComuneAlert]:
    """Pure: i comuni della chat, al suo livello o sopra, e sopra quanto già detto.

    ``delivered`` è il livello più alto già messo in uscita per comune nella
    finestra: lo stesso livello non si ripete, un livello più alto sì.
    """
    mine = set(codes)
    return [
        a
        for a in alerts
        if a.istat_code in mine
        and _RANK[a.level] >= _RANK[min_level]
        and _RANK[a.level] > _RANK.get(delivered.get(a.istat_code, ""), -1)
    ]


@dataclass(frozen=True, slots=True)
class Forecast:
    """Che cosa fa di un messaggio una previsione, non un'allerta."""

    horizon_h: int
    valid_at: datetime


def render(
    hazard: HazardType,
    items: Sequence[ComuneAlert],
    min_level: str,
    *,
    map_url: str | None,
    now: datetime,
    forecast: Forecast | None = None,
) -> str:
    """Pure: il messaggio di una chat, con i soli suoi comuni."""
    pericolo = HAZARD_IT[hazard.value]
    top = max(items, key=lambda a: _RANK[a.level])
    if forecast is None:
        # L'ora: dopo un guasto di Telegram il messaggio può partire tardi.
        titolo = f"⚠ Limen — {pericolo}: {LEVEL_IT[top.level]} (alle {now:%d/%m %H:%M} UTC)"
    else:
        titolo = (
            f"🔮 Limen — previsione {pericolo} a +{forecast.horizon_h} h "
            f"(valida al {forecast.valid_at:%d/%m %H:%M} UTC): {LEVEL_IT[top.level]}"
        )
    righe = [f"<b>{titolo}</b>", ""]
    for a in sorted(items, key=lambda a: (-_RANK[a.level], a.name)):
        n = a.cells_at_least(min_level)
        aree = "1 area" if n == 1 else f"{n} aree"
        soglia = LEVEL_IT[min_level].lower()
        righe.append(
            f"• <b>{html.escape(a.name)}</b> — {LEVEL_IT[a.level]} ({aree} da «{soglia}» in su)"
        )
    if map_url:
        righe += ["", f'🗺 <a href="{html.escape(map_url)}">Apri la mappa</a>']
    if forecast is not None:
        righe += [
            "",
            f"<i>Stima sul meteo previsto ({_FORECAST_BASIS[hazard.value]}): il quadro "
            "operativo resta quello del monitoraggio orario.</i>",
        ]
    if hazard is HazardType.FLOOD:
        righe += ["", f"<i>{copernicus_note(now.year)}</i>"]
    righe += [
        "",
        "<i>Sistema sperimentale, non sostituisce gli avvisi ufficiali. "
        "/stato per la situazione, /stop per non ricevere più niente.</i>",
    ]
    return "\n".join(righe)


async def enqueue(
    cells: Sequence[tuple[str, RiskLevel]],
    *,
    hazard: HazardType,
    aoi_id: str,
    map_base_url: str,
    window: timedelta,
    now: datetime | None = None,
    forecast: Forecast | None = None,
) -> int:
    """Mette in uscita un messaggio per ogni chat che ha qualcosa di nuovo. Ritorna quanti.

    Con ``forecast`` le chat sono solo quelle che hanno chiesto le previsioni,
    e la dedup è quella delle previsioni: un'allerta non zittisce una
    previsione sullo stesso comune, né il contrario. Una chat che fallisce
    non toglie il messaggio alle altre.
    """
    alti = [(c, lv) for c, lv in cells if _RANK[lv.value] >= _RANK[RiskLevel.High.value]]
    if not alti:
        return 0
    istat_per_cella, nomi = await comune_tags_all([c for c, _ in alti])
    alerts = comune_alerts(alti, istat_per_cella, nomi)
    return await enqueue_comuni(
        alerts,
        hazard=hazard,
        aoi_id=aoi_id,
        map_base_url=map_base_url,
        window=window,
        now=now,
        forecast=forecast,
    )


async def enqueue_comuni(
    alerts: Sequence[ComuneAlert],
    *,
    hazard: HazardType,
    aoi_id: str,
    map_base_url: str,
    window: timedelta,
    now: datetime | None = None,
    forecast: Forecast | None = None,
) -> int:
    """Come :func:`enqueue`, ma dai comuni già calcolati (`ALERT__LEVEL=comune`, #884)."""
    if not alerts:
        return 0
    kind = "alert" if forecast is None else "forecast"
    destinatari = [
        (p, mine)
        for p, mine in await subs.recipients([a.istat_code for a in alerts], hazard.value)
        if forecast is None or p.forecasts
    ]
    quando = now or datetime.now(UTC)
    base = map_base_url.rstrip("/")
    map_url = f"{base}/?{urlencode({'aoi': aoi_id})}" if base else None
    cfg = get_settings().notifications.telegram.subscriptions
    n = 0
    for prefs, mine in destinatari:

        def build(
            detti: dict[str, str], prefs: subs.ChatPrefs = prefs, mine: list[str] = mine
        ) -> tuple[str, list[tuple[str, str]]] | None:
            items = for_chat(alerts, mine, prefs.min_level, detti)
            if not items:
                return None
            testo = render(
                hazard, items, prefs.min_level, map_url=map_url, now=quando, forecast=forecast
            )
            return testo, [(a.istat_code, a.level) for a in items]

        try:
            if await subs.enqueue_new(
                prefs.chat_id,
                hazard.value,
                kind,
                build,
                window=window,
                max_attempts=cfg.outbox_max_attempts,
                max_age=timedelta(minutes=cfg.outbox_max_age_minutes),
            ):
                n += 1
        except Exception as exc:
            log.warning("telegram_subscribers.enqueue.failed", error=str(exc)[:300])
    log.info("telegram_subscribers.enqueued", hazard=hazard.value, kind=kind, messages=n)
    return n


def active(settings: TelegramChannelSettings) -> bool:
    """Iscrizioni accese **e** un bot che spedisce: senza token la coda crescerebbe."""
    return bool(
        settings.subscriptions.enabled
        and settings.bot_token
        and settings.bot_token.get_secret_value()
    )


@dataclass(frozen=True, slots=True)
class MessageKind:
    """Un tipo di messaggio che il bot spedisce a un iscritto."""

    kind: str
    #: ``None``: arriva sempre a chi è iscritto, senza chiederlo.
    command: str | None
    description_it: str
    description_en: str


#: Le allerte partono da :func:`enqueue` senza preferenza; previsioni e
#: riepilogo solo con ``forecasts`` / ``daily_summary`` della chat, spenti
#: di default (migrazione delle iscrizioni).
MESSAGES: tuple[MessageKind, ...] = (
    MessageKind(
        "alert",
        None,
        "Le allerte: quando un tuo comune sale ad «Alto» o più (o solo «Molto alto», con "
        "/soglia) per i pericoli che segui.",
        "Alerts: when one of your municipalities reaches «High» or above (or only «Very "
        "high», with /soglia) for the hazards you follow.",
    ),
    MessageKind(
        "forecast",
        "/previsioni",
        "Le previsioni: un comune che il modello vede salire nei prossimi giorni. Solo se le "
        "chiedi con /previsioni sì.",
        "Forecasts: a municipality the model expects to rise in the coming days. Only if you "
        "ask with /previsioni sì.",
    ),
    MessageKind(
        "daily_summary",
        "/riepilogo",
        "Il riepilogo giornaliero: la classe attuale dei tuoi comuni, una volta al giorno. "
        "Solo se lo chiedi con /riepilogo sì.",
        "The daily summary: the current class of your municipalities, once a day. Only if "
        "you ask with /riepilogo sì.",
    ),
)


@dataclass(frozen=True, slots=True)
class PublicInfo:
    """Cosa la pagina pubblica «Notifiche» può sapere del bot. Mai il token."""

    configured: bool
    bot_username: str | None
    bot_url: str | None
    max_municipalities: int
    commands: tuple[BotCommand, ...]
    messages: tuple[MessageKind, ...]


def public_info(settings: TelegramChannelSettings) -> PublicInfo:
    nome = (settings.bot_username or "").strip().lstrip("@") or None
    return PublicInfo(
        configured=active(settings),
        bot_username=nome,
        bot_url=f"https://t.me/{nome}" if nome else None,
        max_municipalities=settings.subscriptions.max_municipalities,
        commands=COMMANDS,
        messages=MESSAGES,
    )


async def enqueue_daily_summaries() -> int:
    """Il riepilogo giornaliero a chi l'ha chiesto: la classe dei suoi comuni adesso."""
    from limen.notifications.telegram_bot import status_text

    n = 0
    for chat_id in await subs.chats_with_daily_summary():
        testo = await status_text(chat_id, title="Limen — riepilogo del giorno, nei tuoi comuni")
        if testo is None:
            continue
        # Nessuna riga di consegna: il riepilogo non è un'allerta e non ne zittisce.
        try:
            if await subs.enqueue(chat_id, testo, "landslide", [], "summary"):
                n += 1
        except Exception as exc:
            log.warning("telegram_subscribers.summary.failed", error=str(exc)[:300])
    log.info("telegram_subscribers.summaries", messages=n)
    return n


__all__ = [
    "MESSAGES",
    "ComuneAlert",
    "Forecast",
    "MessageKind",
    "PublicInfo",
    "active",
    "comune_alerts",
    "enqueue",
    "enqueue_comuni",
    "enqueue_daily_summaries",
    "for_chat",
    "public_info",
    "render",
]
