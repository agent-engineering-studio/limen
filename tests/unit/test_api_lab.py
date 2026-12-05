"""Le API del laboratorio in sola lettura (#834)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api.endpoints import lab
from limen.data.repos import esperimenti_repo as repo

_ADESSO = datetime(2026, 12, 5, 12, tzinfo=UTC)
_E = repo.Esperimento(
    id=1,
    nome="C9 Liguria +24 h",
    descrizione="",
    hazard_type="landslide",
    comando="backtest",
    parametri={"LIMEN_BACKTEST_AOI": "it-liguria"},
    argomenti=[],
    issue=712,
    stato="finito",
    priorita=0,
    creato_at=_ADESSO,
    iniziato_at=_ADESSO,
    finito_at=_ADESSO,
    avanzamento=None,
    metriche={"per_comune": {"eventi": 9, "colti_carico": 4}},
    provenienza=None,
    errore=None,
    decisione=None,
    decisione_nota=None,
    decisione_at=None,
)


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(lab.router)
    return TestClient(app)


def test_la_lista_non_porta_il_report_e_non_si_mette_in_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _lista() -> list[repo.Esperimento]:
        return [_E]

    monkeypatch.setattr(repo, "lista", _lista)
    r = _client().get("/api/lab/esperimenti")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    [e] = r.json()["esperimenti"]
    assert e["metriche"]["per_comune"]["colti_carico"] == 4
    assert e["report"] is None


def test_il_dettaglio_ha_il_report_e_un_id_ignoto_e_404(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _dettaglio(eid: int) -> repo.Esperimento | None:
        return replace(_E, report="# r") if eid == 1 else None

    monkeypatch.setattr(repo, "dettaglio", _dettaglio)
    c = _client()
    assert c.get("/api/lab/esperimenti/1").json()["report"] == "# r"
    assert c.get("/api/lab/esperimenti/2").status_code == 404


def test_non_si_scrive_niente_dalla_mappa() -> None:
    c = _client()
    assert c.post("/api/lab/esperimenti", json={}).status_code == 405


def test_il_programma_dice_per_ogni_issue_le_corse_o_perche_e_bloccata() -> None:
    r = _client().get("/api/lab/programma")
    assert r.status_code == 200
    issue = {i["numero"]: i for i in r.json()["issue"]}
    assert issue[712]["corse"] and issue[712]["bloccata"] is None
    assert issue[828]["corse"] == [] and issue[828]["bloccata"]
