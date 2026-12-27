"""Catalogo dei livelli (#844): copertura, «non so» e cache."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api import dependencies
from limen.api.endpoints import layers as ep
from limen.config.catalogo_dati import carica_catalogo
from limen.core import layer_catalogue
from limen.data.repos import copertura_repo
from limen.data.repos.copertura_repo import ComuneCoverage, Copertura, StepLoad
from limen.data.repos.layers_repo import HazardFreshness

_NOW = datetime(2026, 12, 7, 10, tzinfo=UTC)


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


def _copertura() -> Copertura:
    catalogo = carica_catalogo()
    per_cella = [v.id for v in catalogo.voci if v.misura.colonna is not None]
    per_regione = {
        "it-puglia": {i: (100 if i == "dtm" else 0) for i in per_cella},
        "it-basilicata": dict.fromkeys(per_cella, 0),
    }
    totali = {i: sum(r[i] for r in per_regione.values()) for i in per_cella}
    totali.update({v.id: 7 for v in catalogo.voci if v.misura.tabella is not None})
    return Copertura(
        celle_totali=200,
        regioni=2,
        totali=totali,
        per_regione=per_regione,
        celle_per_regione={"it-puglia": 100, "it-basilicata": 100},
    )


def test_every_catalogue_entry_is_listed_with_source_and_licence() -> None:
    catalogo = carica_catalogo()
    report = layer_catalogue.build(catalogo, _copertura(), {}, now=_NOW)
    assert [s["id"] for s in report["static"]] == [v.id for v in catalogo.voci]
    assert all(s["source"] and s["licence"] for s in report["static"])
    dtm = next(s for s in report["static"] if s["id"] == "dtm")
    assert (dtm["loaded"], dtm["regions_missing"], dtm["counted"]) == (100, 1, "cells")
    comuni = next(s for s in report["static"] if s["id"] == "comuni")
    assert (comuni["counted"], comuni["regions_missing"]) == ("rows", None)
    vicinanza = next(s for s in report["static"] if s["id"] == "vicinanza")
    assert vicinanza["counted"] == "flags"


def test_unreadable_coverage_is_unknown_not_zero() -> None:
    report = layer_catalogue.build(carica_catalogo(), None, {}, now=_NOW)
    assert report["total_cells"] is None
    assert all(s["loaded"] is None and s["regions_missing"] is None for s in report["static"])


def test_freshness_is_reported_per_hazard() -> None:
    f = {"flood": HazardFreshness(10, 4, _NOW, None)}
    report = layer_catalogue.build(carica_catalogo(), _copertura(), f, now=_NOW)
    assert report["hazards"] == [
        {
            "hazard": "flood",
            "assessed_cells": 10,
            "unmeasured_cells": 4,
            "last_assessed_at": _NOW.isoformat(),
            "last_forecast_at": None,
        }
    ]


def _finte_letture(monkeypatch: pytest.MonkeyPatch, copertura: Copertura | None) -> list[int]:
    chiamate: list[int] = []

    async def _leggi(_: object) -> Copertura:
        chiamate.append(1)
        if copertura is None:
            raise RuntimeError("db giù")
        return copertura

    async def _freschezza() -> dict[str, HazardFreshness]:
        return {}

    monkeypatch.setattr(layer_catalogue.copertura_repo, "leggi", _leggi)
    monkeypatch.setattr(layer_catalogue.layers_repo, "freshness", _freschezza)
    return chiamate


async def test_the_coverage_is_read_once_per_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    chiamate = _finte_letture(monkeypatch, _copertura())
    cache = _Cache()
    first = await layer_catalogue.cached(cache)  # type: ignore[arg-type]  # finto DistributedCache
    second = await layer_catalogue.cached(cache)  # type: ignore[arg-type]  # finto DistributedCache
    assert len(chiamate) == 1 and first == second
    assert cache.ttl == layer_catalogue.CACHE_TTL_SECONDS


async def test_a_degraded_read_is_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    chiamate = _finte_letture(monkeypatch, None)
    cache = _Cache()
    report = await layer_catalogue.cached(cache)  # type: ignore[arg-type]  # finto DistributedCache
    await layer_catalogue.cached(cache)  # type: ignore[arg-type]  # finto DistributedCache
    assert report["total_cells"] is None
    assert len(chiamate) == 2 and cache.store == {}


def test_the_endpoint_is_public_and_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    _finte_letture(monkeypatch, _copertura())
    app = FastAPI()
    app.include_router(ep.router)
    app.dependency_overrides[dependencies._get_cache] = _Cache
    c = TestClient(app)
    r = c.get("/api/layers/coverage")
    assert r.status_code == 200
    body = r.json()
    assert body["total_cells"] == 200
    assert {s["id"] for s in body["static"]} >= {"iffi", "pai_frana", "idraulica", "dtm"}
    assert c.post("/api/layers/coverage").status_code == 405


# --- copertura per comune (#848) -------------------------------------------------


class _Conn:
    def __init__(self, riga: dict[str, Any] | None, giri: list[dict[str, Any]]) -> None:
        self.riga = riga
        self.giri = giri
        self.sql: list[tuple[str, tuple[Any, ...]]] = []

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
        self.sql.append((sql, args))
        return self.riga

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.sql.append((sql, args))
        return self.giri


class _Acq:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        return self.conn

    async def __aexit__(self, *_: object) -> None:
        return None


def test_every_bootstrap_step_of_the_catalogue_exists() -> None:
    from limen.integrations.static_bootstrap.fingerprint import STEP_VERSION

    steps = {v.bootstrap_step for v in carica_catalogo().voci if v.bootstrap_step}
    assert steps <= set(STEP_VERSION)
    # Ogni dato della scheda del comune ha una data di caricamento da leggere.
    assert all(v.bootstrap_step for v in copertura_repo.comune_layers(carica_catalogo()))


def _riga_comune(cells: int, dtm: int) -> dict[str, Any]:
    riga: dict[str, Any] = {"name": "Potenza", "aoi_id": "it-basilicata", "cells": cells}
    riga.update(dict.fromkeys((v.id for v in copertura_repo.comune_layers(carica_catalogo())), 0))
    riga["dtm"] = dtm
    return riga


async def test_the_repo_filters_on_the_comune_and_reads_bootstrap_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    giri = [{"dataset": "dem:it-basilicata", "version": "a" * 64, "fetched_at": _NOW}]
    conn = _Conn(_riga_comune(200, 150), giri)
    monkeypatch.setattr(copertura_repo, "acquire", lambda: _Acq(conn))
    cov = await copertura_repo.comune_coverage(carica_catalogo(), "076063")
    assert cov is not None
    assert (cov.cells, cov.with_value["dtm"], cov.aoi_id) == (200, 150, "it-basilicata")
    assert cov.steps["dem"].loaded_at == _NOW
    sql, args = conn.sql[0]
    # Il filtro sul codice dentro il join: niente scansione nazionale.
    assert "cell_comune_tutte t ON t.istat_code = $1" in sql and args == ("076063",)
    assert "near_urban" not in sql  # booleana: non dice copertura
    _, (datasets,) = conn.sql[1]
    assert "dem:it-basilicata" in datasets and "geological:it-basilicata" in datasets


async def test_the_repo_returns_none_for_an_unknown_comune(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _Conn(None, [])
    monkeypatch.setattr(copertura_repo, "acquire", lambda: _Acq(conn))
    assert await copertura_repo.comune_coverage(carica_catalogo(), "999999") is None
    assert len(conn.sql) == 1


def _coverage(cells: int = 200) -> ComuneCoverage:
    voci = copertura_repo.comune_layers(carica_catalogo())
    with_value = dict.fromkeys((v.id for v in voci), 0)
    with_value["dtm"] = 150
    return ComuneCoverage(
        istat_code="076063",
        name="Potenza",
        aoi_id="it-basilicata",
        cells=cells,
        with_value=with_value,
        steps={"dem": StepLoad(version="b" * 64, loaded_at=_NOW)},
    )


def test_comune_coverage_is_a_share_with_the_load_date() -> None:
    report = layer_catalogue.build_comune(carica_catalogo(), _coverage(), "076063", now=_NOW)
    dtm = next(x for x in report["layers"] if x["id"] == "dtm")
    assert dtm["coverage"] == 0.75
    assert (dtm["version"], dtm["loaded_at"]) == ("b" * 12, _NOW.isoformat())
    corine = next(x for x in report["layers"] if x["id"] == "corine")
    # Zero celle con il dato è un dato (0); un passo mai registrato è «non so».
    assert (corine["coverage"], corine["loaded_at"]) == (0.0, None)
    assert "vicinanza" not in {x["id"] for x in report["layers"]}


def test_a_comune_without_cells_is_unknown_not_zero() -> None:
    report = layer_catalogue.build_comune(carica_catalogo(), _coverage(0), "076063", now=_NOW)
    assert all(x["coverage"] is None for x in report["layers"])


async def test_a_degraded_comune_read_is_unknown_and_not_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _giu(*_: object) -> None:
        raise RuntimeError("db giù")

    monkeypatch.setattr(layer_catalogue.copertura_repo, "comune_coverage", _giu)
    cache = _Cache()
    report = await layer_catalogue.cached_comune(cache, "076063")  # type: ignore[arg-type]  # finto DistributedCache
    assert report is not None and report["cells"] is None
    assert all(x["coverage"] is None and x["loaded_at"] is None for x in report["layers"])
    assert cache.store == {}


def _finto_comune(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    chiamate: list[str] = []

    async def _leggi(_: object, istat: str) -> ComuneCoverage | None:
        chiamate.append(istat)
        return _coverage() if istat == "076063" else None

    monkeypatch.setattr(layer_catalogue.copertura_repo, "comune_coverage", _leggi)
    return chiamate


async def test_the_comune_coverage_is_cached_per_comune(monkeypatch: pytest.MonkeyPatch) -> None:
    chiamate = _finto_comune(monkeypatch)
    cache = _Cache()
    await layer_catalogue.cached_comune(cache, "076063")  # type: ignore[arg-type]  # finto DistributedCache
    await layer_catalogue.cached_comune(cache, "076063")  # type: ignore[arg-type]  # finto DistributedCache
    assert chiamate == ["076063"]
    assert f"{layer_catalogue.COMUNE_CACHE_KEY}:076063" in cache.store


def test_the_endpoint_serves_one_comune(monkeypatch: pytest.MonkeyPatch) -> None:
    _finto_comune(monkeypatch)
    app = FastAPI()
    app.include_router(ep.router)
    app.dependency_overrides[dependencies._get_cache] = _Cache
    c = TestClient(app)
    r = c.get("/api/layers/coverage", params={"istat": "076063"})
    assert r.status_code == 200
    body = r.json()
    assert (body["istat_code"], body["cells"]) == ("076063", 200)
    assert next(x for x in body["layers"] if x["id"] == "dtm")["coverage"] == 0.75
    assert c.get("/api/layers/coverage", params={"istat": "999999"}).status_code == 404
    assert c.get("/api/layers/coverage", params={"istat": "abc"}).status_code == 422


def test_data_no_engine_reads_is_not_said_to_feed_the_score() -> None:
    """Il catalogo è pubblico: «entra nel punteggio» deve essere vero (#1127)."""
    report = layer_catalogue.build(carica_catalogo(), _copertura(), {}, now=_NOW)
    in_score = {s["id"] for s in report["static"] if s["in_score"]}
    assert {"dtm", "iffi", "pai_frana", "idraulica", "corine"} <= in_score
    assert not in_score & {
        "edifici_sensibili",
        "pir_comuni",
        "comuni",
        "vicinanza",
        "strade",
        "wui",
        "quota_sul_fondo",
        "firms_storico",
    }
