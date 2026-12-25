"""La pagina «Meteo» (#861) sul PostGIS vero: il rapporto sta in ``app_cache``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.core import weather_intelligence as rules
from limen.data.caching.postgres_cache import PostgresCache
from limen.data.db import acquire
from limen.integrations.openmeteo import weather_status as ws

pytestmark = pytest.mark.integration

_NOW = datetime(2026, 12, 7, 21, tzinfo=UTC)


async def test_report_is_cached_with_a_short_ttl(
    clean_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    async def _build(now: datetime | None = None) -> rules.WeatherReport:
        nonlocal calls
        calls += 1
        return rules.WeatherReport(
            checked_at=_NOW,
            operational_model="ecmwf_ifs025",
            spread_models=["dwd_icon_eu"],
            models=[
                rules.ModelReport(
                    id="dwd_icon_eu",
                    name="ICON-EU (DWD, Germania)",
                    roles=["spread"],
                    domain="dwd_icon_eu",
                    status="stalled",
                    last_run=datetime(2026, 11, 30, 12, tzinfo=UTC),
                    run_available=None,
                    run_age_hours=177.0,
                    data_until=None,
                    stalled_since=datetime(2026, 11, 30, 12, tzinfo=UTC),
                )
            ],
            endpoints=[rules.EndpointReport("forecast", "own")],
            consumers=[],
        )

    monkeypatch.setattr(ws, "build_report", _build)
    cache = PostgresCache()
    prima = datetime.now(tz=UTC)
    first = await ws.cached_report(cache)
    dopo = datetime.now(tz=UTC)
    second = await ws.cached_report(cache)
    assert calls == 1
    assert first == second
    async with acquire() as conn:
        scade = await conn.fetchval("SELECT expires_at FROM app_cache WHERE key = $1", ws.CACHE_KEY)
    # La scadenza la scrive l'orologio dell'applicazione: quello del database,
    # in una macchina virtuale, può essere sfasato di qualche millesimo.
    ttl = timedelta(seconds=ws.CACHE_TTL_SECONDS)
    assert prima + ttl <= scade <= dopo + ttl

    from limen.api.schemas import WeatherStatusResponse

    body = WeatherStatusResponse.model_validate(second)
    assert body.models[0].status == "stalled"
    assert body.models[0].stalled_since == datetime(2026, 11, 30, 12, tzinfo=UTC)
