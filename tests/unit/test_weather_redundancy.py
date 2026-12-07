"""La ridondanza dei modelli meteo dello sweep (#859).

Il 30/11/2026 il bucket di Open-Meteo ha fermato i domini DWD e l'istanza
propria ha continuato a rispondere 200 con serie vuote. Questi test fissano le
regole del ripiego: un modello fermo o vuoto passa il tick al successivo della
catena, un modello solo per finestra, il modello usato nella provenienza,
catena esaurita ⇒ «non misurato» e mai zero, e con il primario sano niente
cambia (bundle identici byte per byte).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import pytest
from structlog.testing import capture_logs

from limen.agents.executors.meteo_fetch import MeteoFetchExecutor
from limen.config.settings import get_settings
from limen.core import weather_intelligence as rules
from limen.core.features.assembler import assemble_bundles
from limen.core.models.context import MonitoringContext
from limen.data.caching.cached_openmeteo import _snapshot_key
from limen.integrations.openmeteo import redundancy
from limen.integrations.openmeteo.dtos import MeteoSnapshot, ModelRain, WeatherSample
from limen.integrations.openmeteo.redundancy import (
    BucketRunHealth,
    exclude_stalled,
    window_problem,
)
from limen.integrations.weather import OpenMeteoWeatherSource

_T = datetime(2026, 12, 8, 6, 20, tzinfo=UTC)
_BBOX = (15.0, 37.95, 15.5, 38.4)
_PRIMARY = "ecmwf_ifs025"
#: La pioggia oraria di ogni modello: diversa, così si vede da dove viene.
_MM = {_PRIMARY: 1.0, "icon_eu": 2.0, "gfs_global": 3.0}

State = Literal["ok", "empty", "stale"]


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("OPENMETEO__PROFILE", "")
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "http://openmeteo:8080/v1/forecast")
    monkeypatch.setenv("OPENMETEO__MODELS", _PRIMARY)
    monkeypatch.setenv("OPENMETEO__SWEEP_FALLBACK_MODELS", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _fallback(monkeypatch: pytest.MonkeyPatch, chain: str) -> None:
    monkeypatch.setenv("OPENMETEO__SWEEP_FALLBACK_MODELS", chain)
    get_settings.cache_clear()


def _series(start: datetime, end: datetime, mm: float, state: State) -> list[WeatherSample]:
    out: list[WeatherSample] = []
    t = start.replace(minute=0, second=0, microsecond=0)
    # I dati di un modello fermo finiscono sei ore prima della valutazione.
    last = end - timedelta(hours=6) if state == "stale" else end
    while t <= end:
        value = None if state == "empty" or t > last else mm
        out.append(WeatherSample(timestamp=t, precipitation_mm=value, soil_moisture_0_7_cm=0.3))
        t += timedelta(hours=1)
    return out


class _Client:
    """Un'istanza Open-Meteo finta: ogni modello nel suo stato."""

    def __init__(self, states: dict[str, State]) -> None:
        self.states = states
        self.calls: list[tuple[str, str]] = []

    def _model(self, kw: dict[str, Any]) -> str:
        return str(kw.get("model") or _PRIMARY)

    async def get_meteo_snapshot(self, **kw: Any) -> MeteoSnapshot | None:
        model = self._model(kw)
        self.calls.append(("snapshot", model))
        return MeteoSnapshot(
            centroid_lon=15.25,
            centroid_lat=38.2,
            window_start=kw["window_start"],
            window_end=kw["window_end"],
            samples=_series(kw["window_start"], kw["window_end"], _MM[model], self.states[model]),
            source="open-meteo:forecast",
        )

    async def get_api(self, *, days: int, **_kw: Any) -> dict[str, float]:
        return {f"api_{days}d": 42.0}

    async def get_rainfall_grid(self, **kw: Any) -> list[list[WeatherSample]]:
        model = self._model(kw)
        self.calls.append(("grid", model))
        serie = _series(kw["window_start"], kw["window_end"], _MM[model], self.states[model])
        return [list(serie) for _ in kw["nodes"]]

    async def get_fire_weather_grid(self, **kw: Any) -> list[list[WeatherSample]]:
        return [[] for _ in kw["nodes"]]


class _Health:
    def __init__(self, stalled: Iterable[str] = ()) -> None:
        self.stalled = frozenset(stalled)
        self.asked: list[list[str]] = []

    async def stalled_models(self, models: Iterable[str], now: datetime) -> frozenset[str]:
        asked = list(models)
        self.asked.append(asked)
        return self.stalled & frozenset(asked)


def _ctx() -> MonitoringContext:
    return MonitoringContext(
        aoi_id="it-prova",
        valuation_time=_T,
        bbox=_BBOX,
        cell_ids=("a", "b"),
        cell_centroids={"a": (15.1, 38.0), "b": (15.4, 38.3)},
    )


async def _run(client: _Client, health: _Health) -> MonitoringContext:
    source = OpenMeteoWeatherSource(client, health=health)
    return await MeteoFetchExecutor(source=source, window_hours=6, rain_node_deg=0.25).run(_ctx())


def _bundles_json(ctx: MonitoringContext) -> list[str]:
    return [b.model_dump_json() for b in assemble_bundles(ctx)]


# ---------------------------------------------------------------------------
# Quando una serie non serve
# ---------------------------------------------------------------------------
def test_window_problem() -> None:
    start = _T - timedelta(hours=6)
    assert window_problem([_series(start, _T, 1.0, "ok")], _T) is None
    assert window_problem([_series(start, _T, 1.0, "empty")], _T) == "empty"
    assert window_problem([], _T) == "empty"
    assert window_problem([_series(start, _T, 1.0, "stale")], _T) == "stale_data"
    # Una serie vuota e una sana: la finestra ha dati.
    assert window_problem([[], _series(start, _T, 1.0, "ok")], _T) is None


# ---------------------------------------------------------------------------
# Corse ferme dal bucket
# ---------------------------------------------------------------------------
def _meta(initialised: datetime) -> rules.RunMeta:
    return rules.RunMeta(
        initialised=initialised,
        available=None,
        data_end=None,
        update_interval=timedelta(hours=6),
    )


async def test_bucket_health_reads_the_meta_once_per_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 12, 8, 6, tzinfo=UTC)
    metas = {
        "ecmwf_ifs025": _meta(now - timedelta(hours=8)),
        "dwd_icon_eu": _meta(datetime(2026, 11, 30, 12, tzinfo=UTC)),
        "ncep_gfs025": None,
    }
    letti: list[str] = []

    async def fetch(domain: str, _client: Any) -> rules.RunMeta | None:
        letti.append(domain)
        return metas[domain]

    monkeypatch.setattr(redundancy, "fetch_run_meta", fetch)
    clock = [0.0]
    health = BucketRunHealth(ttl_seconds=900, clock=lambda: clock[0])
    models = [_PRIMARY, "icon_eu", "gfs_global", "senza_dominio"]

    assert await health.stalled_models(models, now) == {"icon_eu"}
    # Un metadato illeggibile (GFS) non è «fermo»: decide la serie.
    assert sorted(letti) == ["dwd_icon_eu", "ecmwf_ifs025", "ncep_gfs025"]
    await health.stalled_models(models, now)
    assert len(letti) == 3, "dentro il TTL non si rilegge il bucket"
    clock[0] = 901.0
    await health.stalled_models(models, now)
    assert len(letti) == 6


async def test_bucket_health_on_the_public_api_never_stalls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L'API pubblica serve ancora ICON-EU: il bucket fermo non la riguarda."""
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "")
    get_settings.cache_clear()

    async def fetch(*_a: Any) -> rules.RunMeta | None:
        raise AssertionError("niente bucket con la previsione pubblica")

    monkeypatch.setattr(redundancy, "fetch_run_meta", fetch)
    assert await BucketRunHealth().stalled_models(["icon_eu"], _T) == frozenset()


# ---------------------------------------------------------------------------
# La scelta del modello di un tick
# ---------------------------------------------------------------------------
async def test_without_a_chain_nothing_changes() -> None:
    client = _Client({_PRIMARY: "empty"})
    health = _Health(stalled=[_PRIMARY])
    out = await _run(client, health)
    assert health.asked == [], "senza catena nessuna domanda al bucket"
    assert client.calls == [("snapshot", _PRIMARY), ("grid", _PRIMARY)]
    assert out.notes["meteo"] == {
        "provider": "open-meteo",
        "endpoint": "forecast",
        "model": _PRIMARY,
        "self_hosted": True,
    }


async def test_healthy_primary_gives_byte_identical_bundles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: dict[str, State] = {_PRIMARY: "ok", "icon_eu": "ok", "gfs_global": "ok"}
    before = await _run(_Client(states), _Health())

    _fallback(monkeypatch, "icon_eu,gfs_global")
    client = _Client(states)
    after = await _run(client, _Health())

    assert _bundles_json(after) == _bundles_json(before)
    assert after.notes["meteo"] == before.notes["meteo"]
    assert {m for _, m in client.calls} == {_PRIMARY}, "i ripieghi non si leggono"


async def test_stalled_primary_hands_the_tick_to_the_next_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fallback(monkeypatch, "icon_eu,gfs_global")
    client = _Client({_PRIMARY: "ok", "icon_eu": "ok", "gfs_global": "ok"})
    with capture_logs() as logs:
        out = await _run(client, _Health(stalled=[_PRIMARY]))

    assert client.calls == [("snapshot", "icon_eu"), ("grid", "icon_eu")]
    assert out.notes["meteo"]["model"] == "icon_eu"
    assert out.notes["meteo"]["primary"] == _PRIMARY
    assert out.notes["meteo"]["skipped"] == [{"model": _PRIMARY, "reason": "stalled_run"}]
    degradati = [e for e in logs if e["event"] == "integration.degraded"]
    assert degradati and degradati[0]["reason"] == "stalled_run"
    assert degradati[0]["next_model"] == "icon_eu"
    piogge = {s.precipitation_mm for serie in out.rainfall_by_node for s in serie}
    assert piogge == {_MM["icon_eu"]}


@pytest.mark.parametrize("state", ["empty", "stale"])
async def test_missing_or_stale_primary_falls_back_without_mixing(
    monkeypatch: pytest.MonkeyPatch, state: State
) -> None:
    _fallback(monkeypatch, "icon_eu,gfs_global")
    client = _Client({_PRIMARY: state, "icon_eu": "empty", "gfs_global": "ok"})
    out = await _run(client, _Health())

    reason = "empty" if state == "empty" else "stale_data"
    assert out.notes["meteo"]["model"] == "gfs_global"
    assert out.notes["meteo"]["skipped"] == [
        {"model": _PRIMARY, "reason": reason},
        {"model": "icon_eu", "reason": "empty"},
    ]
    # Un modello solo nella finestra: centroide e griglia vengono da GFS.
    assert out.meteo_samples and {s.precipitation_mm for s in out.meteo_samples} == {3.0}
    assert {s.precipitation_mm for serie in out.rainfall_by_node for s in serie} == {3.0}
    for bundle in assemble_bundles(out):
        assert {s.precipitation_mm for s in bundle.dynamic.rainfall.samples} == {3.0}


async def test_exhausted_chain_is_not_measured_never_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fallback(monkeypatch, "icon_eu,gfs_global")
    client = _Client({_PRIMARY: "stale", "icon_eu": "empty", "gfs_global": "ok"})
    with capture_logs() as logs:
        out = await _run(client, _Health(stalled=["gfs_global"]))

    assert ("grid", "gfs_global") not in client.calls, "una corsa ferma non si legge"
    meteo = out.notes["meteo"]
    assert meteo["model"] is None and meteo["measured"] is False
    assert [s["reason"] for s in meteo["skipped"]] == ["stale_data", "empty", "stalled_run"]
    assert out.meteo_samples == () and out.rain_nodes == ()
    assert out.soil_moisture_0_7 is None
    for bundle in assemble_bundles(out):
        rain = bundle.dynamic.rainfall
        assert not rain.measured, "nessuna pioggia letta è «non misurato», non 0 mm"
        assert all(s.precipitation_mm != 0.0 for s in rain.samples)
    assert any(
        e["event"] == "integration.degraded" and e["reason"] == "chain_exhausted" for e in logs
    )


async def test_the_primary_is_not_repeated_in_the_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    _fallback(monkeypatch, f"{_PRIMARY}, icon_eu,,icon_eu")
    assert get_settings().openmeteo.sweep_fallback == (_PRIMARY, "icon_eu")
    client = _Client({_PRIMARY: "empty", "icon_eu": "ok"})
    out = await _run(client, _Health())
    assert [m for _, m in client.calls] == [_PRIMARY, _PRIMARY, "icon_eu", "icon_eu"]
    assert out.notes["meteo"]["model"] == "icon_eu"


def test_a_fallback_snapshot_has_its_own_cache_key() -> None:
    """La serie ferma del primario in cache non torna al posto del ripiego."""
    base = _snapshot_key(aoi_id="a", window_start=_T, window_end=_T)
    assert base == f"meteo:v3:a:{_T.isoformat()}:{_T.isoformat()}"
    assert _snapshot_key(aoi_id="a", window_start=_T, window_end=_T, model="icon_eu") != base


# ---------------------------------------------------------------------------
# La forbice
# ---------------------------------------------------------------------------
async def test_exclude_stalled_keeps_the_model_with_its_reason() -> None:
    rains = [
        ModelRain(model="ecmwf_ifs025", mm=10.0, valid_hours=72),
        ModelRain(model="dwd_icon_eu", mm=8.0, valid_hours=72),
    ]
    out = await exclude_stalled(rains, _Health(stalled=["dwd_icon_eu"]), _T)
    assert out == [
        rains[0],
        ModelRain(model="dwd_icon_eu", mm=None, valid_hours=72, reason="stalled"),
    ]
    assert await exclude_stalled(None, _Health(), _T) is None
    assert await exclude_stalled(rains, _Health(), _T) is rains
