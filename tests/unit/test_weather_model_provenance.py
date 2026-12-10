"""Il modello meteo che ha risposto davvero (#859): in ``/api/provenienza`` e in
``limen weather-check``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from limen.api.jobs.hourly_monitoring import sweep_metrics
from limen.cli import weather_check as wc
from limen.core.weather_canary import (
    ChainLink,
    chain_choice,
    chain_probe,
    chain_state,
    render_chain,
)
from limen.core.weather_intelligence import SweepWeatherRun, sweep_weather
from limen.integrations.openmeteo.weather_status import chain_link

ORA = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
T = datetime(2026, 12, 10, 9, 5, tzinfo=UTC)


# --- provenienza ----------------------------------------------------------------


def _run(aoi: str, hazard: str, meteo: dict[str, Any]) -> SweepWeatherRun:
    return SweepWeatherRun(aoi_id=aoi, hazard=hazard, at=T, meteo=meteo)


def test_sweep_weather_says_model_fallback_and_why() -> None:
    out = sweep_weather(
        [
            _run("it-puglia", "landslide", {"model": "ecmwf_ifs025", "self_hosted": True}),
            _run(
                "it-liguria",
                "flood",
                {
                    "model": "icon_seamless",
                    "primary": "ecmwf_ifs025",
                    "skipped": [{"model": "ecmwf_ifs025", "reason": "stale_data"}],
                },
            ),
            _run(
                "it-molise",
                "landslide",
                {
                    "model": None,
                    "primary": "ecmwf_ifs025",
                    "measured": False,
                    "skipped": [
                        {"model": "ecmwf_ifs025", "reason": "empty"},
                        {"model": "icon_seamless", "reason": "stalled_run"},
                    ],
                },
            ),
        ]
    )
    assert out["models"] == ["ecmwf_ifs025", "icon_seamless"]
    assert out["fallback"] is True
    assert out["unmeasured"] == 1
    regioni = {r["aoi_id"]: r for r in out["regions"]}
    assert regioni["it-puglia"]["fallback"] is False
    assert regioni["it-puglia"]["primary"] == "ecmwf_ifs025"
    liguria = regioni["it-liguria"]
    assert (liguria["model"], liguria["primary"], liguria["fallback"]) == (
        "icon_seamless",
        "ecmwf_ifs025",
        True,
    )
    assert liguria["skipped"] == [{"model": "ecmwf_ifs025", "reason": "stale_data"}]
    assert liguria["at"] == T.isoformat()
    molise = regioni["it-molise"]
    assert molise["measured"] is False and molise["fallback"] is False


def test_sweep_weather_without_runs_is_neutral() -> None:
    assert sweep_weather([]) == {
        "models": [],
        "fallback": False,
        "unmeasured": 0,
        "regions": [],
    }


def test_sweep_weather_ignores_malformed_skipped() -> None:
    out = sweep_weather([_run("a", "landslide", {"model": "m", "skipped": "x"})])
    [r] = out["regions"]
    assert r["skipped"] == [] and r["fallback"] is False


def _result(notes: dict[str, Any]) -> SimpleNamespace:
    ctx = SimpleNamespace(assessment=None, assessment_id=7, notes=notes)
    return SimpleNamespace(context=ctx, nodes=[])


def test_sweep_metrics_carry_the_weather_provenance() -> None:
    meteo = {"model": "icon_seamless", "primary": "ecmwf_ifs025", "skipped": []}
    assert sweep_metrics(_result({"meteo": meteo}), cells=3)["meteo"] == meteo
    assert "meteo" not in sweep_metrics(_result({}), cells=3)


# --- weather-check: la catena -------------------------------------------------


def _payload(last_hour: datetime | None, hours: int = 6) -> dict[str, Any]:
    start = ORA.replace(minute=0) - timedelta(hours=hours)
    times = [int((start + timedelta(hours=i)).timestamp()) for i in range(hours * 2)]
    values = [0.2 if last_hour is not None and t <= last_hour.timestamp() else None for t in times]
    return {"hourly": {"time": times, "precipitation": values}}


def test_chain_state_follows_the_sweep_rule() -> None:
    state, until = chain_state(_payload(ORA + timedelta(hours=3)), ORA)
    assert state == "ok" and until is not None
    assert chain_state(_payload(None), ORA) == ("empty", None)
    assert chain_state({"error": True}, ORA) == ("empty", None)
    state, until = chain_state(_payload(ORA - timedelta(hours=2)), ORA)
    assert state == "stale_data"
    assert until == ORA.replace(minute=0) - timedelta(hours=2)


def test_chain_probe_names_the_model_only_when_there_is_one() -> None:
    assert chain_probe("icon_seamless").query()["models"] == "icon_seamless"
    assert "models" not in chain_probe(None).query()
    assert chain_probe(None).query()["timeformat"] == "unixtime"


def test_chain_choice_and_render() -> None:
    links = [
        ChainLink("ecmwf_ifs025", "stale_data", data_until=ORA - timedelta(hours=2)),
        ChainLink("icon_eu", "stalled_run"),
        ChainLink("icon_seamless", "ok"),
    ]
    assert chain_choice(links) == "icon_seamless"
    testo = "\n".join(render_chain(links))
    assert "1. ecmwf_ifs025   primario  stale_data" in testo
    assert "2. icon_eu        ripiego   stalled_run" in testo
    assert "lo sweep userebbe icon_seamless: ripiego" in testo

    assert "(il primario)" in render_chain([ChainLink("m", "ok")])[-1]
    esaurita = [ChainLink("a", "empty"), ChainLink("b", "error", error="HTTP 503")]
    assert chain_choice(esaurita) is None
    righe = render_chain(esaurita)
    assert "— HTTP 503" in righe[2] and "catena esaurita" in righe[-1]
    assert render_chain([]) == []


async def test_chain_link_reads_states_and_never_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        model = request.url.params.get("models")
        if model == "rotto":
            return httpx.Response(503, text="giù")
        if model == "muto":
            raise httpx.ConnectError("rifiutata")
        if model == "vecchio":
            return httpx.Response(200, json=_payload(ORA - timedelta(hours=5)))
        return httpx.Response(200, json=_payload(ORA + timedelta(hours=3)))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        url = "http://meteo/v1/forecast"
        ok = await chain_link(None, url, client, ORA)
        assert (ok.model, ok.state) == ("best_match", "ok")
        assert (await chain_link("vecchio", url, client, ORA)).state == "stale_data"
        rotto = await chain_link("rotto", url, client, ORA)
        assert (rotto.state, rotto.error) == ("error", "HTTP 503")
        muto = await chain_link("muto", url, client, ORA)
        assert muto.state == "error" and muto.error is not None


class _Health:
    def __init__(self, stalled: set[str]) -> None:
        self.stalled = stalled

    async def stalled_models(self, models: Any, now: datetime) -> frozenset[str]:
        return frozenset(m for m in models if m in self.stalled)


async def test_check_chain_skips_stalled_without_asking(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wc, "sweep_chain", lambda: ["ecmwf_ifs025", "icon_eu", "icon_seamless"])
    asked: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = request.url.params.get("models")
        asked.append(model)
        if model == "ecmwf_ifs025":
            return httpx.Response(200, json=_payload(None))
        return httpx.Response(200, json=_payload(ORA + timedelta(hours=3)))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        links = await wc.check_chain("http://meteo/v1/forecast", client, ORA, _Health({"icon_eu"}))
    assert [(link.model, link.state) for link in links] == [
        ("ecmwf_ifs025", "empty"),
        ("icon_eu", "stalled_run"),
        ("icon_seamless", "ok"),
    ]
    assert asked == ["ecmwf_ifs025", "icon_seamless"]
    assert chain_choice(links) == "icon_seamless"


def test_sweep_chain_is_primary_then_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.config.settings import get_settings
    from limen.integrations.openmeteo import redundancy

    monkeypatch.setenv("OPENMETEO__MODELS", "ecmwf_ifs025")
    monkeypatch.setenv("OPENMETEO__SWEEP_FALLBACK_MODELS", "ecmwf_ifs025, icon_seamless,icon_eu")
    get_settings.cache_clear()
    try:
        assert redundancy.sweep_chain() == ["ecmwf_ifs025", "icon_seamless", "icon_eu"]
    finally:
        get_settings.cache_clear()
