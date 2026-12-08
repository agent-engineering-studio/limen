"""L'anteprima della suscettibilità senza IFFI: API, CLI e laboratorio (#815)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api import dependencies
from limen.api.endpoints import susceptibility
from limen.cli import susceptibility_validate as cli
from limen.core.lab import ParametriNonValidiError, valida
from limen.core.susceptibility_validation import CellFactors
from limen.data.repos import susceptibility_repo as repo

_MODELLO = {
    "aoi_id": "it-test",
    "truth": "iffi",
    "fitted_at": "2026-12-08T10:00:00+00:00",
    "cells": 100,
    "cases": 10,
    "prior": 1.0,
    "slope_edges": [10.0, 20.0, 30.0],
    "twi_edges": [5.0],
    "ratios": {"slope": {"<10": 0.5, "10-20": 1.0, "20-30": 2.0, ">=30": 3.0}, "lithology": {}},
    "score_quantiles": [-1.0, 0.0, 0.5, 1.0, 1.1],
    "s_quantiles": [0.0, 0.2, 0.4, 0.6, 0.8],
    "auc": {"no_iffi": 0.7, "s_static": 0.66, "iffi_density": 0.71},
}


class _Store:
    def __init__(self, dati: dict[str, bytes] | None = None, errore: Exception | None = None):
        self.dati = dati or {}
        self.errore = errore

    async def get(self, key: str) -> bytes:
        if self.errore is not None:
            raise self.errore
        if key not in self.dati:
            raise FileNotFoundError(key)
        return self.dati[key]


def _client(monkeypatch: pytest.MonkeyPatch, store: _Store) -> TestClient:
    async def _cell(cell_id: str) -> repo.CellStatic | None:
        if cell_id != "c1":
            return None
        return repo.CellStatic("it-test", CellFactors(35.0, None, None, None), 0.5)

    monkeypatch.setattr(repo, "cell", _cell)
    app = FastAPI()
    app.include_router(susceptibility.router)
    app.dependency_overrides[dependencies._get_deps] = lambda: SimpleNamespace(object_store=store)
    return TestClient(app)


def _url(cell: str = "c1") -> str:
    return f"/api/cell/{cell}/susceptibility-experimental"


def test_anteprima_con_modello(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _Store({"susceptibility/experimental/it-test.json": json.dumps(_MODELLO).encode()})
    r = _client(monkeypatch, store).get(_url())
    assert r.status_code == 200
    body: dict[str, Any] = r.json()
    assert body["experimental"] is True
    assert body["used_in_score"] is False
    assert body["s_static"] == 0.5
    m = body["model"]
    assert m["score"] == pytest.approx(1.0986, abs=1e-3)  # ln 3, sola pendenza
    assert m["percentile"] == 80.0
    assert m["s_percentile"] == 60.0
    assert m["unknown"] == ["land_cover", "lithology", "twi"]
    assert m["auc"]["s_static"] == 0.66


def test_senza_modello_niente_anteprima_e_non_e_un_errore(monkeypatch: pytest.MonkeyPatch) -> None:
    body = _client(monkeypatch, _Store()).get(_url()).json()
    assert body["model"] is None
    assert body["s_static"] == 0.5


def test_archivio_guasto_degrada_a_neutro(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _client(monkeypatch, _Store(errore=OSError("disco"))).get(_url())
    assert r.status_code == 200
    assert r.json()["model"] is None
    assert r.headers["cache-control"] == "no-store"


def test_cella_ignota_404(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _client(monkeypatch, _Store()).get(_url("zz")).status_code == 404


def test_protocollo_dall_ambiente(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("BLOCK_M", "FOLDS", "BUFFER_BLOCKS", "PRIOR", "RESAMPLES", "SEED"):
        monkeypatch.setenv(cli.PREFIX + k, "")
    assert cli.protocol_from_env() == cli.sv.ValidationProtocol()
    monkeypatch.setenv(cli.PREFIX + "BLOCK_M", "10000")
    monkeypatch.setenv(cli.PREFIX + "FOLDS", "3")
    p = cli.protocol_from_env()
    assert (p.block_m, p.folds) == (10000.0, 3)


async def test_cli_senza_regione_o_con_verita_sconosciuta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(cli.PREFIX + "AOI", "")
    assert await cli.run() == 2
    monkeypatch.setenv(cli.PREFIX + "AOI", "it-test")
    monkeypatch.setenv(cli.PREFIX + "TRUTH", "cronaca")
    assert await cli.run() == 2


def test_il_laboratorio_non_salva_il_modello() -> None:
    base = {"LIMEN_SUSCEPTIBILITY_AOI": "it-puglia", "LIMEN_SUSCEPTIBILITY_TRUTH": "events"}
    assert valida("susceptibility-validate", base, []) == base
    with pytest.raises(ParametriNonValidiError):
        valida("susceptibility-validate", {**base, "LIMEN_SUSCEPTIBILITY_SAVE": "1"}, [])
    with pytest.raises(ParametriNonValidiError):
        valida("susceptibility-validate", {**base, "LIMEN_SUSCEPTIBILITY_BLOCK_M": "500"}, [])
    with pytest.raises(ParametriNonValidiError):
        valida("susceptibility-validate", {"LIMEN_SUSCEPTIBILITY_TRUTH": "iffi"}, [])
