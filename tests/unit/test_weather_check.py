"""Il canary meteo (#862): conta i valori non nulli e decide l'uscita."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from limen.cli import weather_check as wc
from limen.cli.main import _build_parser

_PIOGGIA = wc.Probe(
    name="p",
    consumer="test",
    endpoint="archive",
    block="hourly",
    variables=("precipitation",),
    params={},
    models=("cerra",),
)


def test_series_keys_suffix_only_with_several_models() -> None:
    assert _PIOGGIA.series_keys() == ["precipitation"]
    multi = wc.Probe(
        name="m",
        consumer="t",
        endpoint="forecast",
        block="hourly",
        variables=("precipitation",),
        params={},
        models=("a", "b"),
    )
    assert multi.series_keys() == ["precipitation_a", "precipitation_b"]
    assert multi.query()["models"] == "a,b"
    assert multi.query()["hourly"] == "precipitation"


def test_all_null_series_is_empty_even_with_http_200_shape() -> None:
    [count] = wc.count_series({"hourly": {"precipitation": [None] * 48}}, _PIOGGIA)
    assert (count.known, count.total, count.ok) == (0, 48, False)


def test_missing_series_or_block_counts_zero_of_zero() -> None:
    assert wc.count_series({"hourly": {}}, _PIOGGIA)[0].total == 0
    assert not wc.count_series({"error": True}, _PIOGGIA)[0].ok
    assert not wc.count_series([1, 2], _PIOGGIA)[0].ok


def test_partial_series_passes_unless_consumer_needs_it_complete() -> None:
    payload = {"hourly": {"precipitation": [0.1, None, 0.0]}}
    assert wc.count_series(payload, _PIOGGIA)[0].ok
    completa = wc.Probe(**{**_asdict(_PIOGGIA), "complete": True})
    [count] = wc.count_series(payload, completa)
    assert (count.known, count.total, count.ok) == (2, 3, False)


def test_exit_code_fails_on_any_empty_series_or_error() -> None:
    buona = wc.ProbeResult(_PIOGGIA, "u", counts=[wc.SeriesCount("x", 3, 3)])
    vuota = wc.ProbeResult(_PIOGGIA, "u", counts=[wc.SeriesCount("x", 0, 48)])
    errore = wc.ProbeResult(_PIOGGIA, "u", error="HTTP 503")
    assert wc.exit_code([buona]) == 0
    assert wc.exit_code([buona, vuota]) == 1
    assert wc.exit_code([buona, errore]) == 1
    assert wc.exit_code([]) == 1


def test_base_url_points_every_endpoint_at_the_instance() -> None:
    urls = wc.resolve_urls("http://127.0.0.1:8085/")
    assert urls == {
        "forecast": "http://127.0.0.1:8085/v1/forecast",
        "archive": "http://127.0.0.1:8085/v1/archive",
        "flood": "http://127.0.0.1:8085/v1/flood",
        "marine": "http://127.0.0.1:8085/v1/marine",
    }


def test_probes_ask_the_consumers_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wc, "weather_model", lambda: "ecmwf_ifs025")
    probes = {p.name: p for p in wc.build_probes(datetime(2026, 12, 7, tzinfo=UTC))}
    assert probes["sweep"].models == ("ecmwf_ifs025",) and probes["sweep"].required
    assert probes["archive-era5"].models == ("era5",)
    assert probes["archive-cerra"].models == ("cerra",)
    assert probes["api-30"].params["end_date"] == "2026-12-06"
    assert probes["rain-models"].complete
    assert {p.endpoint for p in probes.values()} == {"forecast", "archive", "flood", "marine"}


async def test_run_probe_counts_through_mocked_http() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["models"] == "cerra"
        return httpx.Response(200, json={"hourly": {"precipitation": [None, None]}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await wc.run_probe(_PIOGGIA, "http://meteo/v1/archive", client)
    assert result.error is None
    assert not result.ok
    assert "VUOTA (0/2)" in "\n".join(wc.render(result))


async def test_run_probe_reports_http_error_without_raising() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": True, "reason": "modello sconosciuto"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await wc.run_probe(_PIOGGIA, "http://meteo/v1/archive", client)
    assert result.error is not None and "400" in result.error
    assert wc.exit_code([result]) == 1


def test_cli_parses_weather_check() -> None:
    args = _build_parser().parse_args(["weather-check", "--base-url", "http://x:8085"])
    assert args.command == "weather-check"
    assert args.base_url == "http://x:8085"


def _asdict(p: wc.Probe) -> dict[str, object]:
    return {f: getattr(p, f) for f in p.__dataclass_fields__}


async def test_timed_get_records_duration_also_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.integrations.openmeteo import client as om

    registrate: list[dict[str, str]] = []

    class _Isto:
        def record(self, value: float, attributes: dict[str, str]) -> None:
            assert value >= 0.0
            registrate.append(attributes)

    class _Metriche:
        openmeteo_api_duration = _Isto()

    monkeypatch.setattr(om, "get_metrics", lambda: _Metriche())

    def handler(request: httpx.Request) -> httpx.Response:
        stato = 200 if request.url.path.endswith("ok") else 404
        return httpx.Response(stato, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await om.timed_get("http://meteo/ok", client=client, params={}, call="a")
        resp = await om.timed_get("http://meteo/ko", client=client, params={}, call="b")
    assert resp.status_code == 404
    assert registrate == [{"call": "a", "outcome": "ok"}, {"call": "b", "outcome": "error"}]


def test_openmeteo_image_is_written_once() -> None:
    """Istanza, sincronizzatori e script di sync: una sola versione (#862)."""
    from pathlib import Path

    radice = Path(__file__).resolve().parents[2]
    compose = (radice / "infra/docker/docker-compose.meteo.yml").read_text()
    script = (radice / "scripts/openmeteo_sync.sh").read_text()
    assert compose.count("ghcr.io/open-meteo/open-meteo:") == 1
    assert compose.count("image: *openmeteo-image") == 2
    assert "open-meteo:latest" not in script
    assert "docker-compose.meteo.yml" in script
