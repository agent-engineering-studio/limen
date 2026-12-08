"""La pagina «Notifiche» (#838): il bot è attivo solo con token e iscrizioni,
e la risposta pubblica non porta mai il token."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from limen.api.endpoints import notifications as ep
from limen.config.settings import (
    NotificationsSettings,
    Settings,
    TelegramChannelSettings,
    TelegramSubscriptionsSettings,
)
from limen.notifications.telegram_bot import COMMANDS, INFORMATIVA

_TOKEN = "123456789:AAH-segretissimo-non-deve-uscire"


class _Deps:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings


def _get(tg: TelegramChannelSettings) -> TestClient:
    app = FastAPI()
    app.state.deps = _Deps(Settings(notifications=NotificationsSettings(telegram=tg)))
    app.include_router(ep.router)
    return TestClient(app)


def test_configured_bot_never_returns_the_token() -> None:
    tg = TelegramChannelSettings(
        bot_token=SecretStr(_TOKEN),
        bot_username="@limen_allerte_bot",
        subscriptions=TelegramSubscriptionsSettings(enabled=True),
    )
    resp = _get(tg).get("/api/notifications/telegram")
    assert resp.status_code == 200
    assert _TOKEN not in resp.text
    assert "AAH-segretissimo" not in resp.text
    body = resp.json()
    assert body["configured"] is True
    assert body["bot_username"] == "limen_allerte_bot"
    assert body["bot_url"] == "https://t.me/limen_allerte_bot"
    assert [c["command"] for c in body["commands"]] == [c.command for c in COMMANDS]
    assert {m["kind"]: m["command"] for m in body["messages"]} == {
        "alert": None,
        "forecast": "/previsioni",
        "daily_summary": "/riepilogo",
    }


def test_token_without_subscriptions_is_not_configured() -> None:
    tg = TelegramChannelSettings(bot_token=SecretStr(_TOKEN))
    resp = _get(tg).get("/api/notifications/telegram")
    assert _TOKEN not in resp.text
    assert resp.json()["configured"] is False


def test_no_token_is_not_configured() -> None:
    tg = TelegramChannelSettings(subscriptions=TelegramSubscriptionsSettings(enabled=True))
    body = _get(tg).get("/api/notifications/telegram").json()
    assert body["configured"] is False
    assert body["bot_username"] is None
    assert body["bot_url"] is None


def test_every_listed_command_is_in_the_bot_greeting() -> None:
    for c in COMMANDS:
        if c.command != "/start":
            assert c.command in INFORMATIVA
