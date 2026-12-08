"""Il bot Telegram con le iscrizioni per comune (#838).

Riceve i comandi in long polling (``getUpdates``) dentro ``limen worker``: una
replica, nessuna porta pubblica. Un'iscrizione non è un login — si tiene il
``chat_id`` e i codici ISTAT, mai le coordinate.

:func:`handle` traduce un aggiornamento in risposte (e in scritture sulle
iscrizioni); :class:`TelegramBot` fa il ciclo; :class:`BotApi` è l'unico punto
che parla con l'API di Telegram, e non scrive mai il token nei log.
"""

from __future__ import annotations

import asyncio
import contextlib
import html
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from tenacity import RetryError

from limen.config.settings import TelegramChannelSettings
from limen.core.logging import get_logger
from limen.core.models.risk import RiskLevel
from limen.data.repos import telegram_subscriptions_repo as subs
from limen.integrations._http import SharedHttpClient, fetch_with_retry
from limen.report.palette import RISK_CLASSES

log = get_logger(__name__)

# «Allagamento» come nel resto di Limen: il punteggio non è un avviso di piena.
HAZARD_IT: dict[str, str] = {"landslide": "frana", "flood": "allagamento", "wildfire": "incendio"}
_HAZARD_BY_IT: dict[str, str] = {
    **{v: k for k, v in HAZARD_IT.items()},
    "frane": "landslide",
    "allagamenti": "flood",
    "alluvione": "flood",
    "alluvioni": "flood",
    "incendi": "wildfire",
}
_YES = {"si", "sì", "on", "attiva"}
_NO = {"no", "off", "disattiva"}
LEVEL_IT: dict[str, str] = {c.level.value: c.label_it for c in RISK_CLASSES}


def copernicus_note(year: int) -> str:
    """L'attribuzione che la licenza CEMS chiede su ogni punteggio di allagamento."""
    from limen.report.regioni_pdf import attribuzione_copernicus

    return attribuzione_copernicus(year)


_MAX_CHOICES = 8


@dataclass(frozen=True, slots=True)
class BotCommand:
    """Un comando che :func:`handle` capisce, con l'uso e una riga per lingua."""

    command: str
    usage: str
    description_it: str
    description_en: str


#: I comandi del bot, nell'ordine dell'informativa. La pagina «Notifiche» li
#: legge da qui: un comando nuovo va aggiunto qui e in :func:`_command`.
COMMANDS: tuple[BotCommand, ...] = (
    BotCommand(
        "/start",
        "/start",
        "Spiega cosa fa il bot, che dati tiene e quali comandi capisce (anche /help, /aiuto).",
        "Explains what the bot does, what data it keeps and its commands (also /help, /aiuto).",
    ),
    BotCommand(
        "/comune",
        "/comune <nome>",
        "Iscrive al comune; in alternativa condividi la posizione.",
        "Subscribes to a municipality; or share your location instead.",
    ),
    BotCommand(
        "/miei",
        "/miei",
        "Elenca i comuni seguiti e le preferenze.",
        "Lists the municipalities you follow and your preferences.",
    ),
    BotCommand(
        "/rimuovi",
        "/rimuovi [comune]",
        "Toglie un comune dalle iscrizioni.",
        "Removes a municipality from your subscriptions.",
    ),
    BotCommand(
        "/stato",
        "/stato",
        "La classe di pericolo attuale nei tuoi comuni.",
        "The current hazard class in your municipalities.",
    ),
    BotCommand(
        "/pericoli",
        "/pericoli frana allagamento incendio",
        "Sceglie i pericoli da seguire (frana, allagamento, incendio).",
        "Chooses the hazards to follow (landslide, flood, wildfire).",
    ),
    BotCommand(
        "/soglia",
        "/soglia alto | molto alto",
        "Allerte da «Alto» in su (predefinito) o solo «Molto alto».",
        "Alerts from «High» up (default) or only «Very high».",
    ),
    BotCommand(
        "/previsioni",
        "/previsioni sì | no",
        "Attiva o disattiva le previsioni dei prossimi giorni.",
        "Turns forecasts for the coming days on or off.",
    ),
    BotCommand(
        "/riepilogo",
        "/riepilogo sì | no",
        "Attiva o disattiva il riepilogo giornaliero.",
        "Turns the daily summary on or off.",
    ),
    BotCommand(
        "/stop",
        "/stop",
        "Cancella la chat e tutte le iscrizioni.",
        "Deletes the chat and all its subscriptions.",
    ),
)

INFORMATIVA = (
    "<b>Limen — allerte per comune</b>\n\n"
    "Ti scrivo quando il modello di Limen porta ad «Alto» o più il pericolo di frana, "
    "allagamento o incendio, <b>solo per i comuni a cui ti iscrivi</b>. Per gli "
    "allagamenti è una stima del modello, non un avviso di piena.\n\n"
    "Per iscriverti: condividi la posizione (📎 → Posizione) oppure scrivi "
    "<code>/comune Bari</code>.\n\n"
    "<b>Che dati tengo</b>: l'identificativo di questa chat e i codici ISTAT dei "
    "comuni scelti, con le tue preferenze. <b>Non conservo la posizione</b>: "
    "serve solo a trovare il comune. <code>/stop</code> cancella tutto.\n\n"
    "Limen è un sistema sperimentale: <b>non sostituisce gli avvisi ufficiali</b> "
    "della Protezione Civile.\n\n"
    "Comandi: " + ", ".join(c.command for c in COMMANDS if c.command != "/start")
)


@dataclass(frozen=True, slots=True)
class Reply:
    chat_id: int
    text: str
    buttons: tuple[tuple[str, str], ...] = ()
    #: Per un pulsante premuto: la risposta che toglie l'orologio.
    callback_id: str | None = None

    def body(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": self.text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if self.buttons:
            out["reply_markup"] = {
                "inline_keyboard": [[{"text": t, "callback_data": d}] for t, d in self.buttons]
            }
        return out


class TelegramApiError(RuntimeError):
    def __init__(self, status: int, description: str, retry_after: float | None) -> None:
        super().__init__(f"telegram {status}: {description}")
        self.status = status
        self.description = description
        self.retry_after = retry_after


_TRANSPORT: tuple[type[BaseException], ...] = (httpx.HTTPError, RetryError, TimeoutError, OSError)


class BotApi:
    """Le chiamate all'API del bot. Il token sta nell'URL: mai nei log."""

    def __init__(self, settings: TelegramChannelSettings) -> None:
        token = settings.bot_token.get_secret_value() if settings.bot_token else ""
        if not token:
            raise ValueError("bot_token vuoto")
        self._token = token
        self._base = f"{settings.api_base_url.rstrip('/')}/bot{self._token}"

    def redact(self, text: str) -> str:
        return text.replace(self._token, "***")

    async def call(
        self,
        method: str,
        body: Mapping[str, Any],
        *,
        timeout_s: float = 15.0,
        retry: bool = True,
    ) -> Any:
        """Il ``result`` della chiamata; :class:`TelegramApiError` se Telegram dice no.

        Un guasto di trasporto sale come ``ConnectionError`` col token tolto.
        ``retry=False`` per ``sendMessage``: ripetere un POST dopo un timeout
        manda due volte lo stesso messaggio, e un 429 dice già quanto aspettare.
        """
        client = await SharedHttpClient.get()
        try:
            resp = await fetch_with_retry(
                "POST",
                f"{self._base}/{method}",
                client=client,
                max_attempts=4 if retry else 1,
                json=body,
                timeout=timeout_s,
            )
        except httpx.HTTPStatusError as exc:
            resp = exc.response
        except _TRANSPORT as exc:
            raise ConnectionError(self.redact(f"{type(exc).__name__}: {exc}")) from None
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if resp.status_code >= 400 or not data.get("ok", False):
            params = data.get("parameters") or {}
            raise TelegramApiError(
                resp.status_code,
                self.redact(str(data.get("description") or "")),
                float(params["retry_after"]) if "retry_after" in params else None,
            )
        return data.get("result")


def _label(c: subs.Comune) -> str:
    regione = c.aoi_id.removeprefix("it-").replace("-", " ").title()
    return f"{c.name} ({regione}, ISTAT {c.istat_code})"


def _args(text: str) -> str:
    parts = text.split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


async def _iscrivi(chat_id: int, comune: subs.Comune, cfg: TelegramChannelSettings) -> str:
    esito = await subs.subscribe(
        chat_id, comune.istat_code, max_municipalities=cfg.subscriptions.max_municipalities
    )
    nome = html.escape(_label(comune))
    if esito == "added":
        return f"✅ Iscritto a <b>{nome}</b>. Ti scriverò quando questo comune sale ad «Alto»."
    if esito == "already":
        return f"Sei già iscritto a <b>{nome}</b>."
    return (
        f"Hai già {cfg.subscriptions.max_municipalities} comuni: togline uno con "
        "/rimuovi prima di aggiungerne un altro."
    )


async def _comune(chat_id: int, query: str, cfg: TelegramChannelSettings) -> Reply:
    if not query:
        return Reply(chat_id, "Scrivi il nome del comune, per esempio <code>/comune Matera</code>.")
    trovati = await subs.search(query, limit=_MAX_CHOICES)
    if not trovati:
        return Reply(chat_id, f"Nessun comune trovato per «{html.escape(query)}».")
    esatti = [c for c in trovati if c.name.casefold() == query.casefold()]
    if len(trovati) == 1 or len(esatti) == 1:
        return Reply(chat_id, await _iscrivi(chat_id, (esatti or trovati)[0], cfg))
    return Reply(
        chat_id,
        "Quale comune?",
        buttons=tuple((_label(c), f"sub:{c.istat_code}") for c in trovati),
    )


def _prefs_text(p: subs.ChatPrefs) -> str:
    pericoli = ", ".join(HAZARD_IT[h] for h in p.hazards) or "nessuno"
    soglia = "solo «Molto alto»" if p.min_level == RiskLevel.VeryHigh.value else "da «Alto» in su"
    return (
        f"Pericoli: <b>{pericoli}</b> · soglia: <b>{soglia}</b> · "
        f"previsioni: <b>{'sì' if p.forecasts else 'no'}</b> · "
        f"riepilogo giornaliero: <b>{'sì' if p.daily_summary else 'no'}</b>"
    )


async def status_text(chat_id: int, title: str = "Adesso, nei tuoi comuni") -> str | None:
    """La classe attuale dei comuni della chat; ``None`` se non ne segue nessuno."""
    righe = await subs.status_of(chat_id)
    if not righe:
        return None
    out = [f"<b>{title}</b>"]
    for r in righe:
        # Un comune senza celle misurate non è un comune calmo.
        classe = LEVEL_IT.get(r.worst_class, r.worst_class) if r.measured else "non misurato"
        out.append(f"• {html.escape(r.name)} · {HAZARD_IT.get(r.hazard, r.hazard)}: {classe}")
    if any(r.hazard == "flood" for r in righe):
        out += ["", f"<i>{copernicus_note(datetime.now(UTC).year)}</i>"]
    return "\n".join(out)


async def _command(chat_id: int, text: str, cfg: TelegramChannelSettings) -> Reply:
    comando = text.split(maxsplit=1)[0].split("@", 1)[0].lower()
    args = _args(text)
    if comando in ("/start", "/help", "/aiuto"):
        return Reply(chat_id, INFORMATIVA)
    if comando == "/comune":
        return await _comune(chat_id, args, cfg)
    if comando == "/miei":
        comuni = await subs.subscriptions_of(chat_id)
        prefs = await subs.prefs_of(chat_id)
        if not comuni or prefs is None:
            return Reply(chat_id, "Non sei iscritto a nessun comune.")
        elenco = "\n".join(f"• {html.escape(_label(c))}" for c in comuni)
        return Reply(chat_id, f"<b>I tuoi comuni</b>\n{elenco}\n\n{_prefs_text(prefs)}")
    if comando == "/rimuovi":
        comuni = await subs.subscriptions_of(chat_id)
        if not comuni:
            return Reply(chat_id, "Non sei iscritto a nessun comune.")
        if args:
            scelti = [
                c for c in comuni if c.istat_code == args or c.name.casefold() == args.casefold()
            ]
            if len(scelti) == 1:
                await subs.unsubscribe(chat_id, scelti[0].istat_code)
                return Reply(chat_id, f"Tolto <b>{html.escape(_label(scelti[0]))}</b>.")
        return Reply(
            chat_id,
            "Quale comune togliere?",
            buttons=tuple((_label(c), f"del:{c.istat_code}") for c in comuni),
        )
    if comando == "/stato":
        testo = await status_text(chat_id)
        return Reply(
            chat_id,
            testo or "Non sei iscritto a nessun comune. Usa /comune o condividi la posizione.",
        )
    if comando == "/pericoli":
        if not args:
            prefs = await subs.ensure_chat(chat_id)
            return Reply(
                chat_id,
                f"{_prefs_text(prefs)}\n\nPer cambiarli: <code>/pericoli frana incendio</code> "
                "(frana, allagamento, incendio).",
            )
        parole = args.lower().replace(",", " ").split()
        if not parole or any(w not in _HAZARD_BY_IT for w in parole):
            return Reply(chat_id, "Pericoli ammessi: frana, allagamento, incendio.")
        prefs = await subs.set_hazards(chat_id, {_HAZARD_BY_IT[w] for w in parole})
        return Reply(chat_id, _prefs_text(prefs))
    if comando == "/soglia":
        scelta = args.lower().replace("_", " ").strip()
        livelli = {"alto": RiskLevel.High.value, "molto alto": RiskLevel.VeryHigh.value}
        if scelta not in livelli:
            return Reply(
                chat_id, "Scrivi <code>/soglia alto</code> oppure <code>/soglia molto alto</code>."
            )
        return Reply(chat_id, _prefs_text(await subs.set_min_level(chat_id, livelli[scelta])))
    if comando in ("/previsioni", "/riepilogo"):
        campo = "forecasts" if comando == "/previsioni" else "daily_summary"
        scelta = args.lower()
        if scelta not in _YES | _NO:
            return Reply(
                chat_id, f"Scrivi <code>{comando} sì</code> oppure <code>{comando} no</code>."
            )
        return Reply(chat_id, _prefs_text(await subs.set_flag(chat_id, campo, scelta in _YES)))
    if comando == "/stop":
        await subs.delete_chat(chat_id)
        return Reply(chat_id, "Ho cancellato questa chat e tutte le sue iscrizioni. Ciao!")
    return Reply(chat_id, "Comando sconosciuto. /start spiega cosa so fare.")


async def handle(update: Mapping[str, Any], cfg: TelegramChannelSettings) -> list[Reply]:
    """Le risposte a un aggiornamento di Telegram. Ignora ciò che non capisce."""
    cb = update.get("callback_query")
    if isinstance(cb, Mapping):
        msg = cb.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        data = str(cb.get("data") or "")
        if not isinstance(chat_id, int):
            return []
        azione, _, codice = data.partition(":")
        if azione == "sub":
            comune = await subs.get_comune(codice)
            testo = await _iscrivi(chat_id, comune, cfg) if comune else "Comune non trovato."
        elif azione == "del":
            tolto = await subs.unsubscribe(chat_id, codice)
            testo = "Tolto." if tolto else "Non eri iscritto a quel comune."
        else:
            return []
        return [Reply(chat_id, testo, callback_id=str(cb.get("id") or "") or None)]

    msg = update.get("message")
    if not isinstance(msg, Mapping) or (msg.get("from") or {}).get("is_bot"):
        return []
    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    if not isinstance(chat_id, int):
        return []
    privata = chat.get("type") == "private"
    loc = msg.get("location")
    if isinstance(loc, Mapping):
        # La posizione serve solo a trovare il comune: non si scrive.
        comune = await subs.comune_at(float(loc["longitude"]), float(loc["latitude"]))
        if comune is None:
            return [Reply(chat_id, "Non trovo un comune coperto da Limen in quel punto.")]
        return [Reply(chat_id, await _iscrivi(chat_id, comune, cfg))]
    text = str(msg.get("text") or "").strip()
    if not text.startswith("/"):
        # Il testo libero è un nome di comune solo in privato: in un gruppo
        # (anche quello degli operatori, stesso token) è conversazione.
        if not text or not privata:
            return []
        return [await _comune(chat_id, text, cfg)]
    return [await _command(chat_id, text, cfg)]


class TelegramBot:
    """Due cicli: i comandi in long polling e la coda dei messaggi in uscita.

    Un guasto di una risposta o di un invio non ferma il bot, e il bot non
    ferma mai il worker.
    """

    def __init__(self, cfg: TelegramChannelSettings) -> None:
        self._cfg = cfg
        self._api = BotApi(cfg)
        self._offset: int | None = None

    def _err(self, exc: BaseException) -> str:
        return self._api.redact(f"{type(exc).__name__}: {exc}")[:300]

    async def send(self, reply: Reply) -> None:
        if reply.callback_id:
            with contextlib.suppress(TelegramApiError, ConnectionError):
                await self._api.call(
                    "answerCallbackQuery", {"callback_query_id": reply.callback_id}
                )
        await self._api.call("sendMessage", reply.body(), retry=False)

    async def poll_once(self) -> int:
        """Un giro di ``getUpdates``. Ritorna quanti aggiornamenti ha trattato."""
        timeout = self._cfg.subscriptions.poll_timeout_seconds
        body: dict[str, Any] = {
            "timeout": timeout,
            "allowed_updates": ["message", "callback_query"],
        }
        if self._offset is not None:
            body["offset"] = self._offset
        # Senza retry: un 429 dice già quanto aspettare, e lo aspetta il ciclo.
        updates = await self._api.call("getUpdates", body, timeout_s=timeout + 15, retry=False)
        for update in updates or []:
            # Avanzare prima di rispondere: un aggiornamento che fa fallire
            # la risposta non torna in loop a ogni giro.
            self._offset = int(update["update_id"]) + 1
            try:
                for reply in await handle(update, self._cfg):
                    await self.send(reply)
            except Exception as exc:
                log.warning("telegram_bot.update.failed", error=self._err(exc))
        return len(updates or [])

    async def drain_once(self) -> float | None:
        """Spedisce i messaggi in coda; ritorna quanto aspettare prima del giro dopo.

        Un 429, un 5xx o un guasto di rete non sono colpa del messaggio: si
        aspetta e si riprova, senza consumarne i tentativi. Una coda piena
        riparte subito. Fra due messaggi alla stessa chat passa almeno un
        secondo, il limite di Telegram per chat.
        """
        cfg = self._cfg.subscriptions
        righe = await subs.pending(
            limit=_BATCH,
            max_age=timedelta(minutes=cfg.outbox_max_age_minutes),
            max_attempts=cfg.outbox_max_attempts,
        )
        pausa = 1.0 / cfg.max_messages_per_second
        orologio = asyncio.get_running_loop().time
        ultimo: dict[int, float] = {}
        for i, r in enumerate(righe):
            attesa = pausa if i else 0.0
            if r.chat_id in ultimo:
                attesa = max(attesa, _PER_CHAT_S - (orologio() - ultimo[r.chat_id]))
            if attesa > 0:
                await asyncio.sleep(attesa)
            ultimo[r.chat_id] = orologio()
            corpo = Reply(r.chat_id, r.text).body()
            try:
                await self._api.call("sendMessage", corpo, retry=False)
            except TelegramApiError as exc:
                if exc.status == 403 or (
                    exc.status == 400 and "chat not found" in exc.description.lower()
                ):
                    # Bot bloccato o chat sparita: l'iscrizione non serve più.
                    await subs.delete_chat(r.chat_id)
                    log.info("telegram_bot.chat_removed", status=exc.status)
                    continue
                if exc.status == 429:
                    return exc.retry_after or 5.0
                if exc.status >= 500:
                    return 30.0
                await subs.mark_failed(r.id, f"{exc.status}: {exc.description}")
                log.warning("telegram_bot.send.refused", status=exc.status, error=exc.description)
                continue
            except ConnectionError as exc:
                log.warning("telegram_bot.send.degraded", error=str(exc)[:300])
                return 30.0
            await subs.mark_sent(r.id)
        return 0.0 if len(righe) == _BATCH else None

    async def _poll_loop(self, stop: asyncio.Event) -> None:
        attesa = 5.0
        while not stop.is_set():
            try:
                await self.poll_once()
                attesa = 5.0
                continue
            except TelegramApiError as exc:
                # 409: un webhook impostato o un altro poller con lo stesso token.
                log.warning("telegram_bot.poll.refused", status=exc.status, error=exc.description)
                if exc.retry_after:
                    attesa = exc.retry_after
                elif exc.status == 409:
                    attesa = 60.0
            except ConnectionError as exc:
                log.warning("telegram_bot.poll.degraded", error=str(exc)[:300])
            except Exception as exc:
                log.warning("telegram_bot.poll.failed", error=self._err(exc))
            await _sleep(stop, attesa)
            attesa = min(attesa * 2, 300.0)

    async def _drain_loop(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                pronto = await self.drain_once()
                attesa = _DRAIN_EVERY_S if pronto is None else pronto
            except Exception as exc:
                log.warning("telegram_bot.drain.failed", error=self._err(exc))
                attesa = 30.0
            await _sleep(stop, min(attesa, 300.0))

    async def run(self, stop: asyncio.Event) -> None:
        log.info("telegram_bot.started")
        try:
            await asyncio.gather(self._poll_loop(stop), self._drain_loop(stop))
        finally:
            # Telegram considera letto un aggiornamento solo alla richiesta
            # successiva: senza questa conferma, al riavvio si rileggono gli
            # ultimi comandi.
            if self._offset is not None:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(
                        self._api.call(
                            "getUpdates", {"offset": self._offset, "timeout": 0}, retry=False
                        ),
                        timeout=5,
                    )
            log.info("telegram_bot.stopped")


_DRAIN_EVERY_S = 5.0
_BATCH = 50
_PER_CHAT_S = 1.0


async def _sleep(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


__all__ = [
    "COMMANDS",
    "HAZARD_IT",
    "LEVEL_IT",
    "BotApi",
    "BotCommand",
    "Reply",
    "TelegramApiError",
    "TelegramBot",
    "copernicus_note",
    "handle",
    "status_text",
]
