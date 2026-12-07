"""«Salute delle sorgenti» (#842): stato per fonte, cosa alimenta, celle non misurate."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from limen.core import salute as rules
from limen.core.models.hazard import HazardType
from limen.data.repos.salute_repo import Misurate, RigaFonte
from limen.integrations import _http, salute

_T = datetime(2026, 12, 7, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _empty_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    salute.svuota()
    monkeypatch.setattr(salute, "_host_open_meteo_locali", lambda: frozenset({"openmeteo"}))


async def test_the_http_status_of_the_error_reaches_the_registry() -> None:
    def _answer(req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, request=req)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as cli:
        with pytest.raises(httpx.HTTPStatusError):
            await _http.fetch_with_retry(
                "GET", "https://flood-api.open-meteo.com/v1/flood", client=cli, max_attempts=1
            )
    assert salute.svuota()["glofas"].stato_http == 503


async def test_a_source_that_does_not_answer_has_no_http_status() -> None:
    def _answer(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("rifiutata", request=req)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as cli:
        with pytest.raises(httpx.ConnectError):
            await _http.fetch_with_retry("GET", "http://openmeteo:8080/v1/forecast", client=cli)
    esito = salute.svuota()["openmeteo_locale"]
    assert esito.errore is not None and esito.stato_http is None


def test_every_source_says_what_it_feeds() -> None:
    for f in salute.FONTI.values():
        assert f.feeds, f.id
    # Una fonte statica non decide mai se una cella è misurata.
    assert not any(a.decides_measured for f in salute.FONTI.values() if f.statica for a in f.feeds)


def test_a_source_never_called_is_unknown_not_ok() -> None:
    assert rules.source_status(None) == "unknown"
    assert rules.source_status(RigaFonte("dpc", None, None, None)) == "unknown"
    assert rules.source_status(RigaFonte("dpc", _T, None, None)) == "ok"
    assert rules.source_status(RigaFonte("dpc", _T - timedelta(hours=1), _T, "x", 429)) == "error"
    assert rules.source_status(RigaFonte("dpc", _T, _T - timedelta(hours=1), "x", 429)) == "ok"


def test_unmeasured_cells_go_only_to_a_failing_source_that_decides_the_measure() -> None:
    rows = [
        RigaFonte("openmeteo", _T - timedelta(hours=3), _T, "Quota esaurita (429)", 429),
        RigaFonte("ingv", None, _T, "La fonte risponde con un errore del server (502).", 502),
        RigaFonte("glofas", _T, None, None),
        RigaFonte("sconosciuta", _T, None, None),
    ]
    cells = {
        "wildfire": Misurate(1_000, 312_550),
        "landslide": Misurate(200, 312_550),
        "flood": Misurate(0, 312_550),
    }
    municipalities = {"wildfire": Misurate(80, 7_800), "landslide": Misurate(10, 7_800)}
    sources, coverage = rules.sources_report(rows, cells, municipalities)

    by_id = {s.id: s for s in sources}
    assert list(by_id) == list(salute.FONTI)
    assert by_id["dpc"].status == "unknown" and by_id["dpc"].last_ok is None
    assert by_id["glofas"].status == "ok"
    om = by_id["openmeteo"]
    assert om.status == "error" and om.http_status == 429
    fire = next(x for x in om.feeds if x.hazard is HazardType.WILDFIRE)
    assert fire.likely_cause and fire.component == "fwi"
    assert fire.cells == rules.Count(1_000, 312_550)
    assert fire.municipalities == rules.Count(80, 7_800)
    # Nessuna cella alluvione non misurata: nessuna causa, e nessuno zero inventato.
    water = next(x for x in om.feeds if x.hazard is HazardType.FLOOD)
    assert not water.likely_cause and water.cells is None
    # INGV giù muove E, un termine additivo: non lascia la frana non misurata.
    assert not any(x.likely_cause for x in by_id["ingv"].feeds)

    by_hazard = {c.hazard: c for c in coverage}
    assert by_hazard[HazardType.WILDFIRE].likely_causes == ["openmeteo"]
    assert by_hazard[HazardType.LANDSLIDE].likely_causes == ["openmeteo"]
    assert by_hazard[HazardType.FLOOD].likely_causes == []
    # Il rollup per comune che manca è ignoto, non zero.
    assert by_hazard[HazardType.FLOOD].municipalities is None


def test_no_assessment_means_no_coverage_row() -> None:
    sources, coverage = rules.sources_report([], {}, {})
    assert coverage == []
    assert all(s.status == "unknown" for s in sources)
    assert all(f.cells is None for s in sources for f in s.feeds)


def test_the_endpoint_is_public_and_has_no_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from limen.api.endpoints import sources as ep

    async def _rows() -> list[RigaFonte]:
        return [RigaFonte("openmeteo", None, _T, "Quota esaurita (429)", 429)]

    async def _cells() -> dict[str, Misurate]:
        return {"wildfire": Misurate(5, 10)}

    async def _municipalities() -> dict[str, Misurate]:
        return {}

    monkeypatch.setattr(ep.salute_repo, "fonti", _rows)
    monkeypatch.setattr(ep.salute_repo, "misurate", _cells)
    monkeypatch.setattr(ep.salute_repo, "comuni_misurati", _municipalities)

    app = FastAPI()
    app.include_router(ep.router)
    r = TestClient(app).get("/api/sources/health")
    assert r.status_code == 200
    body = r.json()
    om = next(s for s in body["sources"] if s["id"] == "openmeteo")
    assert om["status"] == "error" and om["http_status"] == 429
    fire = next(f for f in om["feeds"] if f["hazard"] == "wildfire")
    assert fire["cells"] == {"unmeasured": 5, "total": 10}
    assert fire["municipalities"] is None
    assert body["coverage"] == [
        {
            "hazard": "wildfire",
            "cells": {"unmeasured": 5, "total": 10},
            "municipalities": None,
            "likely_causes": ["openmeteo"],
        }
    ]
