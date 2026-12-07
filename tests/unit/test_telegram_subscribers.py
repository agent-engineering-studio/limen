"""Le allerte agli iscritti per comune (#838): scelta per chat e testo."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
import respx
from pydantic import SecretStr

from limen.config.settings import TelegramChannelSettings
from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.integrations._http import SharedHttpClient
from limen.notifications import telegram_subscribers as ch
from limen.notifications.telegram_bot import BotApi, TelegramApiError

H, VH, M = RiskLevel.High, RiskLevel.VeryHigh, RiskLevel.Moderate
_NOW = datetime(2026, 12, 7, tzinfo=UTC)
_TOKEN = "123:segreto"
_API = "https://tg.test"
_SEND = f"{_API}/bot{_TOKEN}/sendMessage"


def _alerts() -> list[ch.ComuneAlert]:
    cells = [("b1", H), ("b2", M), ("b3", M), ("m1", VH), ("m2", H), ("x", VH)]
    istat = {
        "b1": ["072006"],
        "b2": ["072006"],
        "b3": ["072006"],
        "m1": ["015146"],
        "m2": ["015146"],
    }
    return ch.comune_alerts(cells, istat, {"072006": "Bari", "015146": "Milano"})


def test_una_cella_in_due_comuni_conta_per_entrambi() -> None:
    [a, b] = ch.comune_alerts([("c", H)], {"c": ["X1", "X2"]}, {"X1": "A", "X2": "B"})
    assert (a.istat_code, b.istat_code, a.level, b.level) == ("X1", "X2", "High", "High")


def test_dalle_celle_ai_comuni_senza_le_celle_fuori_comune() -> None:
    bari, milano = sorted(_alerts(), key=lambda a: a.name)
    assert (bari.level, dict(bari.cells)) == ("High", {"High": 1, "Moderate": 2})
    assert milano.level == "VeryHigh" and milano.cells_at_least("High") == 2


def test_iscritto_a_bari_e_allerta_su_milano_nessun_comune() -> None:
    milano = [a for a in _alerts() if a.name == "Milano"]
    assert ch.for_chat(milano, ["072006"], "High", {}) == []
    assert [a.name for a in ch.for_chat(_alerts(), ["072006"], "High", {})] == ["Bari"]


def test_la_soglia_molto_alto_lascia_fuori_alto() -> None:
    scelti = ch.for_chat(_alerts(), ["072006", "015146"], "VeryHigh", {})
    assert [a.name for a in scelti] == ["Milano"]


def test_stessa_classe_non_si_ripete_una_classe_piu_alta_si() -> None:
    """La dedup per chat: un passaggio da Alto a Molto alto riparte (#838)."""
    tutti = ["072006", "015146"]
    assert ch.for_chat(_alerts(), tutti, "High", {"072006": "High", "015146": "VeryHigh"}) == []
    [milano] = ch.for_chat(_alerts(), tutti, "High", {"072006": "High", "015146": "High"})
    assert milano.name == "Milano"


def test_il_testo_conta_le_aree_alla_soglia_della_chat_ed_e_html_sicuro() -> None:
    bari = [a for a in _alerts() if a.name == "Bari"]
    testo = ch.render(HazardType.LANDSLIDE, bari, "High", map_url="https://l.test/?a=<1>", now=_NOW)
    assert "frana: Alto (alle 07/12 00:00 UTC)" in testo and "1 area da «alto» in su" in testo
    assert "Milano" not in testo and "&lt;1&gt;" in testo and "/stop" in testo
    assert "Copernicus" not in testo


def test_gli_allagamenti_portano_l_attribuzione_copernicus() -> None:
    testo = ch.render(HazardType.FLOOD, _alerts(), "High", map_url=None, now=_NOW)
    assert "allagamento:" in testo and "Copernicus" in testo and "2026" in testo


def test_una_previsione_si_presenta_come_previsione() -> None:
    previsione = ch.Forecast(72, datetime(2026, 12, 10, 12, tzinfo=UTC))
    bari = [a for a in _alerts() if a.name == "Bari"]
    testo = ch.render(
        HazardType.LANDSLIDE, bari, "High", map_url=None, now=_NOW, forecast=previsione
    )
    assert "previsione frana a +72 h" in testo and "10/12 12:00 UTC" in testo
    assert "monitoraggio orario" in testo and "⚠" not in testo


@pytest.fixture
async def gateway() -> object:
    await SharedHttpClient.aclose()
    yield
    await SharedHttpClient.aclose()


@respx.mock
async def test_il_token_non_esce_negli_errori(gateway: object) -> None:
    api = BotApi(TelegramChannelSettings(bot_token=SecretStr(_TOKEN), api_base_url=_API))
    respx.post(_SEND).mock(side_effect=httpx.ConnectError(f"boom {_SEND}"))
    with pytest.raises(ConnectionError) as exc:
        await api.call("sendMessage", {}, retry=False)
    assert _TOKEN not in str(exc.value)
    respx.post(_SEND).mock(
        return_value=httpx.Response(
            429,
            json={"ok": False, "description": f"bad {_TOKEN}", "parameters": {"retry_after": 7}},
        )
    )
    with pytest.raises(TelegramApiError) as err:
        await api.call("sendMessage", {}, retry=False)
    assert _TOKEN not in str(err.value) and err.value.retry_after == 7


@respx.mock
async def test_send_message_non_si_ripete(gateway: object) -> None:
    """Un POST ripetuto dopo un 429 o un timeout è un messaggio doppio."""
    api = BotApi(TelegramChannelSettings(bot_token=SecretStr(_TOKEN), api_base_url=_API))
    route = respx.post(_SEND).mock(return_value=httpx.Response(429, json={"ok": False}))
    with pytest.raises(TelegramApiError):
        await api.call("sendMessage", {}, retry=False)
    assert route.call_count == 1


def test_un_token_vuoto_non_fa_un_bot() -> None:
    with pytest.raises(ValueError):
        BotApi(TelegramChannelSettings(bot_token=SecretStr("")))
