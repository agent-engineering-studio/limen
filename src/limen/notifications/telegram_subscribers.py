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

from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.data.repos import telegram_subscriptions_repo as subs
from limen.data.repos.comune_risk import comune_tags
from limen.notifications.telegram_bot import HAZARD_IT, LEVEL_IT, copernicus_note

log = get_logger(__name__)

_RANK: dict[str, int] = {lv.value: i for i, lv in enumerate(RiskLevel)}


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
    istat_per_cella: Mapping[str, str],
    nomi: Mapping[str, str],
) -> list[ComuneAlert]:
    """Pure: dalle celle sopra soglia ai comuni, con la classe peggiore."""
    per: dict[str, dict[str, int]] = {}
    for cell_id, level in cells:
        code = istat_per_cella.get(cell_id)
        if code is None:
            continue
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
        titolo = f"⚠ Limen — {pericolo}: {LEVEL_IT[top.level]}"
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
            "<i>Stima sulla pioggia prevista: il quadro operativo resta quello "
            "del monitoraggio orario.</i>",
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
    previsione sullo stesso comune, né il contrario.
    """
    alti = [(c, lv) for c, lv in cells if _RANK[lv.value] >= _RANK[RiskLevel.High.value]]
    if not alti:
        return 0
    istat_per_cella, nomi = await comune_tags([c for c, _ in alti])
    alerts = comune_alerts(alti, istat_per_cella, nomi)
    if not alerts:
        return 0
    codes = [a.istat_code for a in alerts]
    kind = "alert" if forecast is None else "forecast"
    destinatari = [
        (p, mine)
        for p, mine in await subs.recipients(codes, hazard.value)
        if forecast is None or p.forecasts
    ]
    if not destinatari:
        return 0
    gia = await subs.delivered_within(
        [p.chat_id for p, _ in destinatari], codes, hazard.value, window, kind
    )
    quando = now or datetime.now(UTC)
    base = map_base_url.rstrip("/")
    map_url = f"{base}/?{urlencode({'aoi': aoi_id})}" if base else None
    n = 0
    for prefs, mine in destinatari:
        detti = {code: lv for (chat, code), lv in gia.items() if chat == prefs.chat_id}
        items = for_chat(alerts, mine, prefs.min_level, detti)
        if not items:
            continue
        testo = render(
            hazard, items, prefs.min_level, map_url=map_url, now=quando, forecast=forecast
        )
        await subs.enqueue(
            prefs.chat_id, testo, hazard.value, [(a.istat_code, a.level) for a in items], kind
        )
        n += 1
    log.info("telegram_subscribers.enqueued", hazard=hazard.value, kind=kind, messages=n)
    return n


async def enqueue_daily_summaries() -> int:
    """Il riepilogo giornaliero a chi l'ha chiesto: la classe dei suoi comuni adesso."""
    from limen.notifications.telegram_bot import status_text

    n = 0
    for chat_id in await subs.chats_with_daily_summary():
        testo = await status_text(chat_id, title="Limen — riepilogo del giorno, nei tuoi comuni")
        if testo is None:
            continue
        # Nessuna riga di consegna: il riepilogo non è un'allerta e non ne zittisce.
        await subs.enqueue(chat_id, testo, "landslide", [], "summary")
        n += 1
    log.info("telegram_subscribers.summaries", messages=n)
    return n


__all__ = [
    "ComuneAlert",
    "Forecast",
    "comune_alerts",
    "enqueue",
    "enqueue_daily_summaries",
    "for_chat",
    "render",
]
