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
from limen.data.repos.copertura_repo import Copertura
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
