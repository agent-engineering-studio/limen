"""Il canale degli iscritti al bot per comune (#838).

Dal rollup per comune del payload (``aggregates``) alle chat iscritte a quei
comuni: a ognuna un messaggio con **solo i suoi** comuni, al livello che ha
scelto. Chi segue Bari non riceve Milano. Un invio per chat per allerta; il
rate limit di governo conta comunque un invio per dispatch.
"""

from __future__ import annotations

import asyncio
import html

from limen.config.settings import TelegramChannelSettings
from limen.core.logging import get_logger
from limen.core.models.risk import RiskLevel
from limen.data.repos import telegram_subscriptions_repo as subs
from limen.notifications.base import AlertPayload, ComuneSummary, NotificationChannel
from limen.notifications.telegram_bot import HAZARD_IT, LEVEL_IT, BotApi, Reply, TelegramApiError

log = get_logger(__name__)

_RANK: dict[str, int] = {lv.value: i for i, lv in enumerate(RiskLevel)}
#: Un 429 dice quanto aspettare; oltre questo si rinuncia a quella chat.
_MAX_RETRY_AFTER_S = 30.0


def select(
    aggregates: list[ComuneSummary], codes: list[str], min_level: str
) -> list[ComuneSummary]:
    """Pure: i comuni del payload che la chat segue, al suo livello o sopra."""
    mine = set(codes)
    soglia = _RANK[min_level]
    return [a for a in aggregates if a.istat_code in mine and _RANK[a.max_level.value] >= soglia]


def render(payload: AlertPayload, comuni: list[ComuneSummary]) -> str:
    """Pure: il messaggio di una chat, con i soli suoi comuni."""
    pericolo = HAZARD_IT.get(payload.hazard_type.value, payload.hazard_type.value)
    top = max(comuni, key=lambda a: _RANK[a.max_level.value])
    righe = [f"<b>⚠ Limen — {pericolo}: {LEVEL_IT[top.max_level.value]}</b>", ""]
    for a in sorted(comuni, key=lambda a: (-_RANK[a.max_level.value], a.comune or "")):
        nome = html.escape(a.comune or a.istat_code or "?")
        aree = "1 area" if a.cells_count == 1 else f"{a.cells_count} aree"
        righe.append(f"• <b>{nome}</b> — {LEVEL_IT[a.max_level.value]} ({aree} sopra soglia)")
    if payload.map_url:
        righe += ["", f'🗺 <a href="{html.escape(payload.map_url)}">Apri la mappa</a>']
    righe += [
        "",
        "<i>Sistema sperimentale, non sostituisce gli avvisi ufficiali. "
        "/stato per la situazione, /stop per non ricevere più niente.</i>",
    ]
    return "\n".join(righe)


class TelegramSubscribersChannel(NotificationChannel):
    name = "telegram_subscribers"

    def __init__(self, settings: TelegramChannelSettings) -> None:
        self._settings = settings

    @property
    def is_enabled(self) -> bool:
        return bool(self._settings.subscriptions.enabled and self._settings.bot_token)

    async def _send_one(self, api: BotApi, reply: Reply) -> bool:
        for tentativo in range(2):
            try:
                await api.call("sendMessage", reply.body())
                return True
            except TelegramApiError as exc:
                if exc.status == 403:
                    # Il bot è stato bloccato: l'iscrizione non serve più.
                    await subs.delete_chat(reply.chat_id)
                    log.info("telegram_subscribers.blocked", chat_id=reply.chat_id)
                    return True
                if exc.status == 429 and tentativo == 0 and exc.retry_after is not None:
                    await asyncio.sleep(min(exc.retry_after, _MAX_RETRY_AFTER_S))
                    continue
                log.warning(
                    "telegram_subscribers.send.refused",
                    chat_id=reply.chat_id,
                    status=exc.status,
                    error=exc.description,
                )
                return False
            except ConnectionError as exc:
                log.warning("telegram_subscribers.send.degraded", error=str(exc)[:300])
                return False
        return False

    async def send(self, payload: AlertPayload) -> bool:
        if not self.is_enabled:
            return False
        codes = [a.istat_code for a in payload.aggregates if a.istat_code]
        try:
            destinatari = await subs.recipients(codes, payload.hazard_type.value)
        except Exception as exc:  # una lettura che manca: niente invii, mai un'eccezione
            log.warning("telegram_subscribers.recipients.degraded", error=str(exc)[:300])
            return False
        messaggi = [
            Reply(prefs.chat_id, render(payload, scelti))
            for prefs, mine in destinatari
            if (scelti := select(payload.aggregates, mine, prefs.min_level))
        ]
        if not messaggi:
            log.info("telegram_subscribers.no_recipients", comuni=len(codes))
            return False
        api = BotApi(self._settings)
        pausa = 1.0 / self._settings.subscriptions.max_messages_per_second
        ok = 0
        for i, m in enumerate(messaggi):
            if i:
                await asyncio.sleep(pausa)
            ok += await self._send_one(api, m)
        log.info("telegram_subscribers.sent", chats=len(messaggi), ok=ok)
        return ok == len(messaggi)


__all__ = ["TelegramSubscribersChannel", "render", "select"]
