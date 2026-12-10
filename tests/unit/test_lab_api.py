"""Il container lab-api (#866): REST e MCP in sola lettura sulle stesse letture."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.data.repos import esperimenti_repo as repo
from limen.lab_api import letture
from limen.lab_api import mcp as lab_mcp
from limen.lab_api.rest import router

_ADESSO = datetime(2026, 12, 7, 12, tzinfo=UTC)
_BASE = repo.Esperimento(
    id=1,
    nome="backtest",
    descrizione="",
    hazard_type="landslide",
    comando="backtest",
    parametri={},
    argomenti=[],
    issue=826,
    stato="finito",
    priorita=0,
    creato_at=_ADESSO,
    iniziato_at=_ADESSO,
    finito_at=_ADESSO,
    avanzamento=None,
    metriche={"x": 1},
    provenienza=None,
    errore=None,
    decisione=None,
    decisione_nota=None,
    decisione_at=None,
)
_BENCH = replace(_BASE, id=2, nome="bench", comando="benchmark", metriche={"motori": {"V1": {}}})
_IN_CODA = replace(_BASE, id=3, nome="bench 2", comando="benchmark", stato="in_coda", metriche=None)


@pytest.fixture
def lista(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _lista(limite: int, scarto: int) -> list[repo.Esperimento]:
        return [_IN_CODA, _BENCH, _BASE]

    monkeypatch.setattr(repo, "lista", _lista)


@pytest.mark.usefixtures("lista")
def test_i_benchmark_sono_solo_i_benchmark_e_il_non_finito_non_ha_metriche() -> None:
    app = FastAPI()
    app.include_router(router)
    r = TestClient(app).get("/api/lab/benchmark")
    assert r.status_code == 200
    righe = r.json()["benchmark"]
    assert [b["id"] for b in righe] == [3, 2]
    assert righe[0]["metriche"] is None
    assert righe[1]["metriche"] == {"motori": {"V1": {}}}


def test_le_calibrazioni_hanno_i_blocchi_regolabili_e_l_impronta() -> None:
    cal = letture.calibrazioni()
    assert set(cal) == {"landslide", "flood", "wildfire"}
    for h in cal.values():
        assert len(h["sha256_yaml"]) == 64
        assert "classes" in h["parametri"]
    assert "weights" in cal["landslide"]["parametri"]


def test_il_registro_delle_applicazioni_legge_versioni_e_audit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.data.repos import lab_parameters_repo

    async def versions(limit: int = 100) -> list[Any]:
        return []

    async def audit(limit: int = 200) -> list[dict[str, Any]]:
        return [{"action": "hold", "dry_run": True}]

    monkeypatch.setattr(lab_parameters_repo, "versions", versions)
    monkeypatch.setattr(lab_parameters_repo, "audit", audit)
    app = FastAPI()
    app.include_router(router)
    r = TestClient(app).get("/api/lab/applicazioni").json()
    assert r["applicazioni"] == []
    assert r["apply"] is False
    assert r["audit"] == [{"action": "hold", "dry_run": True}]


@pytest.mark.usefixtures("lista")
async def test_gli_strumenti_mcp_leggono_le_stesse_letture() -> None:
    assert [b["id"] for b in await lab_mcp.lab_benchmark(1)] == [3]
    assert (await lab_mcp.lab_calibrazioni()).keys() == letture.calibrazioni().keys()
    nomi = {f.__name__ for f in lab_mcp.STRUMENTI}
    assert nomi == {
        "lab_esperimenti",
        "lab_esperimento",
        "lab_tentativi",
        "lab_programma",
        "lab_benchmark",
        "lab_calibrazioni",
        "lab_applicazioni",
        "lab_stato",
        "lab_storia",
        "lab_ai_decisions",
        "lab_scheduled_checks",
        "lab_objectives",
    }


def test_il_server_mcp_si_costruisce_senza_i_dati_aperti() -> None:
    pytest.importorskip("mcp")
    server: Any = lab_mcp.costruisci()
    assert server.name == "limen-lab"


def test_l_app_monta_rest_health_e_mcp(lista: None) -> None:
    pytest.importorskip("mcp")
    from limen.lab_api.app import crea_app

    client = TestClient(crea_app("127.0.0.1"))  # senza `with`: niente pool né sessioni MCP
    assert client.get("/health").json() == {"stato": "ok"}
    assert [b["id"] for b in client.get("/api/lab/benchmark").json()["benchmark"]] == [3, 2]
