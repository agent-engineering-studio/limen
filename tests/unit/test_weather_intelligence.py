"""La pagina «Meteo» (#861): corse ferme, endpoint, consumatori, cache."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from limen.core import weather_intelligence as rules
from limen.core.weather_canary import Probe, ProbeResult, SeriesCount
from limen.integrations.openmeteo import weather_status as ws

_NOW = datetime(2026, 12, 7, 21, tzinfo=UTC)
_DWD_STOP = datetime(2026, 11, 30, 12, tzinfo=UTC)


def _meta(init: datetime, step_s: int = 21600) -> rules.RunMeta:
    return rules.RunMeta(
        initialised=init,
        available=init + timedelta(hours=8),
        data_end=None,
        update_interval=timedelta(seconds=step_s),
    )


def test_host_kind_says_own_or_public_never_the_url() -> None:
    assert rules.host_kind(None) == "public"
    assert rules.host_kind("") == "public"
    assert rules.host_kind("http://openmeteo:8080/v1/forecast") == "own"
    assert rules.host_kind("https://api.open-meteo.com/v1/forecast") == "public"


def test_parse_meta_reads_the_bucket_file() -> None:
    meta = rules.parse_meta(
        {
            "last_run_initialisation_time": int(_DWD_STOP.timestamp()),
            "last_run_availability_time": int(_DWD_STOP.timestamp()) + 3600,
            "data_end_time": 1797951600,
            "update_interval_seconds": 10800,
        }
    )
    assert meta is not None
    assert meta.initialised == _DWD_STOP
    assert meta.update_interval == timedelta(hours=3)
    assert rules.parse_meta({"error": True}) is None
    assert rules.parse_meta([1]) is None


def test_last_valid_times_per_model_and_empty_is_none() -> None:
    t0 = int(_NOW.timestamp())
    payload = {
        "hourly": {
            "time": [t0, t0 + 3600, t0 + 7200],
            "precipitation_a": [0.0, 1.0, None],
            "precipitation_b": [None, None, None],
        }
    }
    out = rules.last_valid_times(payload, ["a", "b", "c"])
    assert out == {"a": _NOW + timedelta(hours=1), "b": None}
    single = {"hourly": {"time": [t0], "precipitation": [0.2]}}
    assert rules.last_valid_times(single, ["a"]) == {"a": _NOW}
    assert rules.last_valid_times({"error": True}, ["a"]) == {}


def test_a_stalled_model_says_since_when_never_ok() -> None:
    future = _NOW + timedelta(days=5)
    # DWD sul bucket fermo dal 30/11 (#859), anche se i dati arrivano oltre adesso.
    status, since = rules.model_status(_meta(_DWD_STOP, 10800), True, future, _NOW)
    assert (status, since) == ("stalled", _DWD_STOP)
    # Corsa fresca ma i dati dell'istanza finiscono nel passato: il sync non segue.
    fresh = _meta(_NOW - timedelta(hours=9))
    assert rules.model_status(fresh, True, _NOW - timedelta(days=2), _NOW)[0] == "stalled"
    # Senza metadati, la fine dei dati dice da quando.
    assert rules.model_status(None, True, _NOW - timedelta(days=2), _NOW) == (
        "stalled",
        _NOW - timedelta(days=2),
    )


def test_current_needs_both_a_fresh_run_and_data_beyond_now() -> None:
    fresh = _meta(_NOW - timedelta(hours=9))
    assert rules.model_status(fresh, True, _NOW + timedelta(days=10), _NOW)[0] == "current"
    assert rules.model_status(None, True, _NOW + timedelta(days=10), _NOW)[0] == "unknown"
    assert rules.model_status(fresh, False, None, _NOW)[0] == "unknown"
    assert rules.model_status(fresh, True, None, _NOW)[0] == "empty"


def test_the_stale_threshold_is_never_under_a_day() -> None:
    assert rules.stale_after(_meta(_NOW, 3600)) == timedelta(hours=24)
    assert rules.stale_after(_meta(_NOW, 6 * 3600 * 2)) == timedelta(hours=48)


def test_model_reports_merge_roles_and_keep_unknown_when_endpoint_silent() -> None:
    metas = {"ecmwf_ifs025": _meta(_NOW - timedelta(hours=9)), "dwd_icon_eu": _meta(_DWD_STOP)}
    reports = rules.model_reports(
        "ecmwf_ifs025", ["dwd_icon_eu", "ecmwf_ifs025", "gfs_seamless"], metas, None, _NOW
    )
    by_id = {r.id: r for r in reports}
    assert [r.id for r in reports] == ["ecmwf_ifs025", "dwd_icon_eu", "gfs_seamless"]
    assert by_id["ecmwf_ifs025"].roles == ["operational", "spread"]
    # L'endpoint non ha risposto: una corsa fresca da sola non basta per «ok».
    assert by_id["ecmwf_ifs025"].status == "unknown"
    assert by_id["dwd_icon_eu"].status == "stalled"
    assert by_id["dwd_icon_eu"].stalled_since == _DWD_STOP
    assert by_id["gfs_seamless"].domain == "ncep_gfs025"
    assert by_id["gfs_seamless"].last_run is None


def test_consumer_errors_keep_only_the_kind() -> None:
    probe = Probe("p", "c", "archive", "hourly", ("precipitation",), {}, ("cerra",))
    bad = ProbeResult(probe, "http://secret-host/v1/archive", error="HTTP 503: <html>…")
    gone = ProbeResult(probe, "u", error="ConnectError: http://secret-host refused")
    empty = ProbeResult(probe, "u", counts=[SeriesCount("precipitation", 0, 48)])
    reports = rules.consumer_reports([bad, gone, empty])
    assert [r.error for r in reports] == ["HTTP 503", "ConnectError", None]
    assert not reports[2].ok and reports[2].series[0].known == 0


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith("/static/meta.json"):
        domain = path.split("/")[-3]
        init = _DWD_STOP if domain == "dwd_icon_eu" else _NOW - timedelta(hours=9)
        return httpx.Response(
            200,
            json={
                "last_run_initialisation_time": int(init.timestamp()),
                "update_interval_seconds": 21600,
            },
        )
    params = request.url.params
    if params.get("timeformat") == "unixtime":
        models = params["models"].split(",")
        t = [int(_NOW.timestamp()), int((_NOW + timedelta(days=5)).timestamp())]
        hourly: dict[str, Any] = {"time": t}
        for m in models:
            hourly[f"precipitation_{m}"] = [None, None] if m == "dwd_icon_eu" else [0.1, 0.2]
        return httpx.Response(200, json={"hourly": hourly})
    return httpx.Response(200, json={})


@pytest.fixture
def _mocked_http(monkeypatch: pytest.MonkeyPatch) -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))

    async def _get() -> httpx.AsyncClient:
        return client

    monkeypatch.setattr(ws.SharedHttpClient, "get", _get)
    monkeypatch.setattr(ws, "weather_model", lambda: "ecmwf_ifs025")


@pytest.mark.usefixtures("_mocked_http")
async def test_build_report_through_mocked_http() -> None:
    report = await ws.build_report(_NOW)
    by_id = {m.id: m for m in report.models}
    assert by_id["ecmwf_ifs025"].status == "current"
    # Sul bucket fermo dal 30/11 e senza valori sull'istanza: fermo, non vuoto.
    assert by_id["dwd_icon_eu"].status == "stalled"
    assert by_id["dwd_icon_eu"].stalled_since == _DWD_STOP
    assert report.operational_model == "ecmwf_ifs025"
    assert {e.id for e in report.endpoints} == {"forecast", "archive", "flood", "marine"}
    # Le risposte vuote del finto server: ogni consumatore è senza dato, e lo dice.
    assert report.consumers and not any(c.ok for c in report.consumers)


class _Cache:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.ttl: int | None = None

    async def get_json(self, key: str) -> Any | None:
        return self.store.get(key)

    async def set_json(self, key: str, value: Any, *, ttl_seconds: int) -> None:
        self.store[key] = value
        self.ttl = ttl_seconds

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)


async def test_cached_report_builds_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def _build(now: datetime | None = None) -> rules.WeatherReport:
        nonlocal calls
        calls += 1
        return rules.WeatherReport(_NOW, None, [], [], [], [])

    monkeypatch.setattr(ws, "build_report", _build)
    cache = _Cache()
    first = await ws.cached_report(cache)
    second = await ws.cached_report(cache)
    assert calls == 1 and first == second
    assert cache.ttl == ws.CACHE_TTL_SECONDS


@pytest.mark.usefixtures("_mocked_http")
def test_the_endpoint_is_public_and_carries_no_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from limen.api import dependencies
    from limen.api.endpoints import weather as ep

    monkeypatch.setattr(ws, "datetime", _FrozenDatetime)
    app = FastAPI()
    app.include_router(ep.router)
    app.dependency_overrides[dependencies._get_cache] = _Cache
    r = TestClient(app).get("/api/weather/status")
    assert r.status_code == 200
    body = r.json()
    assert "http" not in r.text.replace("HTTP ", "")
    assert body["operational_model"] == "ecmwf_ifs025"
    dwd = next(m for m in body["models"] if m["id"] == "dwd_icon_eu")
    assert dwd["status"] == "stalled" and dwd["roles"] == ["spread"]


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz: Any = None) -> _FrozenDatetime:  # type: ignore[override]  # firma di datetime.now
        return cls.fromtimestamp(_NOW.timestamp(), tz)


@pytest.mark.usefixtures("_mocked_http")
@pytest.mark.parametrize("forecast_url", ["http://openmeteo:8080/v1/forecast", ""])
async def test_build_report_lists_fallbacks_and_the_spread_left_out(
    monkeypatch: pytest.MonkeyPatch, forecast_url: str
) -> None:
    """I ripieghi dello sweep e i modelli tolti dalla forbice (#859)."""
    from limen.config.settings import get_settings

    monkeypatch.setenv("OPENMETEO__PROFILE", "")
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", forecast_url)
    monkeypatch.setenv("OPENMETEO__SWEEP_FALLBACK_MODELS", "icon_eu,gfs_global")
    get_settings.cache_clear()
    try:
        report = await ws.build_report(_NOW)
    finally:
        get_settings.cache_clear()
    by_id = {m.id: m for m in report.models}
    assert report.fallback_models == ["icon_eu", "gfs_global"]
    assert by_id["icon_eu"].roles == ["fallback"] and by_id["icon_eu"].status == "stalled"
    assert by_id["gfs_global"].domain == "ncep_gfs025"
    # La forbice toglie le corse ferme solo con la previsione sull'istanza:
    # l'API pubblica serve ancora ICON-EU.
    assert report.spread_excluded == (["dwd_icon_eu"] if forecast_url else [])
