"""Il canale degli iscritti per comune (#838): filtro, testo, invii."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from limen.config.settings import TelegramChannelSettings, TelegramSubscriptionsSettings
from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.data.repos import telegram_subscriptions_repo as subs
from limen.integrations._http import SharedHttpClient
from limen.notifications import telegram_subscribers as ch
from limen.notifications.base import AlertPayload, ComuneSummary
from limen.notifications.telegram_bot import BotApi, TelegramApiError

_TOKEN = "123:segreto"
_API = "https://tg.test"
_SEND = f"{_API}/bot{_TOKEN}/sendMessage"


def _cfg(enabled: bool = True) -> TelegramChannelSettings:
    return TelegramChannelSettings(
        bot_token=SecretStr(_TOKEN),
        api_base_url=_API,
        subscriptions=TelegramSubscriptionsSettings(enabled=enabled, max_messages_per_second=30),
    )


def _comune(code: str, nome: str, level: RiskLevel) -> ComuneSummary:
    return ComuneSummary(
        istat_code=code, comune=nome, max_level=level, max_score=0.8, cells_count=3
    )


BARI = _comune("072006", "Bari", RiskLevel.High)
MILANO = _comune("015146", "Milano", RiskLevel.VeryHigh)


def _payload(*aggregates: ComuneSummary) -> AlertPayload:
    return AlertPayload(
        aoi_id="it-puglia",
        hazard_type=HazardType.LANDSLIDE,
        max_level=RiskLevel.VeryHigh,
        max_score=0.9,
        aggregates=list(aggregates),
        summary_it="x",
        pipeline_version="v1",
        dispatched_at=datetime(2026, 12, 7, tzinfo=UTC),
        map_url="https://limen.test/#/mappa?a=1&b=<2>",
    )


def _prefs(chat_id: int, min_level: str = "High") -> subs.ChatPrefs:
    return subs.ChatPrefs(chat_id, ("landslide",), min_level, False, False)


@pytest.fixture
async def gateway() -> Any:
    await SharedHttpClient.aclose()
    yield
    await SharedHttpClient.aclose()


def test_iscritto_a_bari_e_allerta_su_milano_nessun_comune() -> None:
    assert ch.select([MILANO], ["072006"], "High") == []
    assert ch.select([BARI, MILANO], ["072006"], "High") == [BARI]


def test_la_soglia_molto_alto_lascia_fuori_alto() -> None:
    assert ch.select([BARI, MILANO], ["072006", "015146"], "VeryHigh") == [MILANO]


def test_il_testo_ha_solo_i_comuni_della_chat_ed_e_html_sicuro() -> None:
    testo = ch.render(_payload(BARI, MILANO), [BARI])
    assert "Bari" in testo and "Milano" not in testo
    assert "frana: Alto" in testo and "3 aree" in testo
    assert "<2>" not in testo and "&lt;2&gt;" in testo
    assert "/stop" in testo


@respx.mock
async def test_bari_non_riceve_milano(monkeypatch: pytest.MonkeyPatch, gateway: Any) -> None:
    async def recipients(codes: list[str], hazard: str) -> list[Any]:
        assert hazard == "landslide"
        return [(_prefs(1), ["072006"])] if "072006" in codes else []

    monkeypatch.setattr(subs, "recipients", recipients)
    route = respx.post(_SEND).mock(return_value=httpx.Response(200, json={"ok": True}))
    canale = ch.TelegramSubscribersChannel(_cfg())
    assert await canale.send(_payload(MILANO)) is False
    assert not route.called
    assert await canale.send(_payload(BARI, MILANO)) is True
    body = route.calls[0].request.content.decode()
    assert route.call_count == 1 and "Bari" in body and "Milano" not in body


async def test_spento_non_legge_nemmeno_le_iscrizioni(monkeypatch: pytest.MonkeyPatch) -> None:
    async def recipients(*_: Any) -> list[Any]:
        raise AssertionError("non deve leggere")

    monkeypatch.setattr(subs, "recipients", recipients)
    assert await ch.TelegramSubscribersChannel(_cfg(enabled=False)).send(_payload(BARI)) is False


@respx.mock
async def test_403_toglie_la_chat_e_429_aspetta_e_riprova(
    monkeypatch: pytest.MonkeyPatch, gateway: Any
) -> None:
    cancellate: list[int] = []
    attese: list[float] = []

    async def recipients(*_: Any) -> list[Any]:
        return [(_prefs(1), ["072006"]), (_prefs(2), ["072006"])]

    async def delete_chat(chat_id: int) -> bool:
        cancellate.append(chat_id)
        return True

    async def sleep(s: float) -> None:
        attese.append(s)

    monkeypatch.setattr(subs, "recipients", recipients)
    monkeypatch.setattr(subs, "delete_chat", delete_chat)
    monkeypatch.setattr(ch.asyncio, "sleep", sleep)
    risposte = {
        1: [httpx.Response(403, json={"ok": False, "description": "bot was blocked"})],
        2: [
            httpx.Response(
                429, json={"ok": False, "description": "x", "parameters": {"retry_after": 7}}
            ),
            httpx.Response(200, json={"ok": True}),
        ],
    }

    def lato(request: httpx.Request) -> httpx.Response:
        import json

        return risposte[json.loads(request.content)["chat_id"]].pop(0)

    respx.post(_SEND).mock(side_effect=lato)
    # Il 429 lo riprova prima la politica di retry condivisa; qui lo si
    # disattiva per vedere il `retry_after` del canale.
    monkeypatch.setattr("limen.integrations._http._is_retryable_status", lambda e: False)
    assert await ch.TelegramSubscribersChannel(_cfg()).send(_payload(BARI)) is True
    assert cancellate == [1]
    assert 7 in attese


@respx.mock
async def test_il_token_non_esce_negli_errori(gateway: Any) -> None:
    respx.post(_SEND).mock(side_effect=httpx.ConnectError(f"boom {_SEND}"))
    api = BotApi(_cfg())
    with pytest.raises(ConnectionError) as exc:
        await api.call("sendMessage", {})
    assert _TOKEN not in str(exc.value)
    respx.post(_SEND).mock(
        return_value=httpx.Response(400, json={"ok": False, "description": f"bad {_TOKEN}"})
    )
    with pytest.raises(TelegramApiError) as err:
        await api.call("sendMessage", {})
    assert _TOKEN not in str(err.value)
