"""La pagina pubblica «Notifiche» (#838): come iscriversi al bot Telegram.

In sola lettura e senza login, come la mappa. Dice se il bot è attivo su
questa installazione, il suo nome pubblico e i comandi che capisce; **mai il
token**. Non chiama Telegram: il nome viene da ``BOT_USERNAME``, i comandi e i
messaggi da :mod:`limen.notifications.telegram_subscribers`.
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter
from pydantic import BaseModel

from limen.api.dependencies import SettingsDep
from limen.notifications.telegram_subscribers import public_info

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class TelegramCommandItem(BaseModel):
    command: str
    usage: str
    description_it: str
    description_en: str


class TelegramMessageItem(BaseModel):
    kind: str
    command: str | None
    description_it: str
    description_en: str


class TelegramNotificationsResponse(BaseModel):
    configured: bool
    bot_username: str | None
    bot_url: str | None
    max_municipalities: int
    commands: list[TelegramCommandItem]
    messages: list[TelegramMessageItem]


@router.get("/telegram", response_model=TelegramNotificationsResponse)
async def telegram(settings: SettingsDep) -> TelegramNotificationsResponse:
    return TelegramNotificationsResponse.model_validate(
        asdict(public_info(settings.notifications.telegram))
    )
