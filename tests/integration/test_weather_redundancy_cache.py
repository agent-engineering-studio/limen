"""La ridondanza dello sweep con la cache vera in Postgres (#859).

Il centroide sta in ``app_cache`` per mezz'ora. Un ripiego che leggesse la
chiave del primario riceverebbe la serie ferma salvata un attimo prima: la
chiave del ripiego porta il suo modello, quella del primario resta com'era.
HTTP finto con ``respx``, cache sul Postgres di ``testcontainers``.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from limen.config.settings import get_settings
from limen.data.caching.cached_openmeteo import CachedOpenMeteoClient
from limen.integrations._http import SharedHttpClient
from limen.integrations.weather import OpenMeteoWeatherSource

pytestmark = pytest.mark.integration

_FORECAST = "http://openmeteo:8080/v1/forecast"
_BBOX = (15.0, 39.85, 15.5, 40.3)
_END = datetime(2026, 12, 8, 6, tzinfo=UTC)
_START = _END - timedelta(hours=6)


class _NoStall:
    async def stalled_models(self, models: Iterable[str], now: datetime) -> frozenset[str]:
        return frozenset()


def _payload(model: str) -> dict[str, object]:
    t = _START.replace(hour=0)
    times = [(t + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(24)]
    # Il primario risponde come ICON-EU sull'istanza dal 30/11: 200, tutto null.
    rain = [None] * 24 if model == "ecmwf_ifs025" else [2.0] * 24
    return {"hourly": {"time": times, "precipitation": rain}}


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("OPENMETEO__PROFILE", "")
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", _FORECAST)
    monkeypatch.setenv("OPENMETEO__MODELS", "ecmwf_ifs025")
    monkeypatch.setenv("OPENMETEO__SWEEP_FALLBACK_MODELS", "icon_eu")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
async def _reset_http() -> None:
    await SharedHttpClient.aclose()
    yield
    await SharedHttpClient.aclose()


async def test_the_fallback_snapshot_never_reads_the_primary_cache(clean_cache: None) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_payload(request.url.params["models"]))

    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(_FORECAST).mock(side_effect=answer)
        source = OpenMeteoWeatherSource(CachedOpenMeteoClient(), health=_NoStall())
        first = await source.forecast_window(
            aoi_id="it-prova", bbox=_BBOX, nodes=[], window_start=_START, window_end=_END
        )
        calls_after_first = route.call_count
        second = await source.forecast_window(
            aoi_id="it-prova", bbox=_BBOX, nodes=[], window_start=_START, window_end=_END
        )

    for window in (first, second):
        assert window.provenance["model"] == "icon_eu"
        assert window.snapshot is not None
        assert {s.precipitation_mm for s in window.snapshot.samples} == {2.0}
    # Primo tick: primario e ripiego dalla rete; secondo: entrambi dalla cache.
    assert calls_after_first == 2
    assert route.call_count == 2
