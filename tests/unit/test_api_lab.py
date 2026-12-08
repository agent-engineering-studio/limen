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
    async def _lista(limite: int, scarto: int) -> list[repo.Esperimento]:
        assert (limite, scarto) == (200, 0)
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


def test_il_report_si_scarica_in_markdown(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _dettaglio(eid: int) -> repo.Esperimento | None:
        return {1: replace(_E, report="# r"), 3: _E}.get(eid)

    monkeypatch.setattr(repo, "dettaglio", _dettaglio)
    c = _client()
    r = c.get("/api/lab/esperimenti/1/report")
    assert r.status_code == 200
    assert r.text == "# r" and r.headers["content-type"].startswith("text/markdown")
    assert c.get("/api/lab/esperimenti/3/report").status_code == 404
    assert c.get("/api/lab/esperimenti/2/report").status_code == 404


def test_non_si_scrive_niente_dalla_mappa() -> None:
    c = _client()
    assert c.post("/api/lab/esperimenti", json={}).status_code == 405


def test_il_programma_dice_per_ogni_issue_le_corse_o_perche_e_bloccata() -> None:
    r = _client().get("/api/lab/programma")
    assert r.status_code == 200
    issue = {i["numero"]: i for i in r.json()["issue"]}
    assert issue[712]["corse"] and issue[712]["bloccata"] is None
    assert issue[828]["corse"] == [] and issue[828]["bloccata"]


def test_la_lista_si_sfoglia_entro_un_tetto(monkeypatch: pytest.MonkeyPatch) -> None:
    chiesti: list[tuple[int, int]] = []

    async def _lista(limite: int, scarto: int) -> list[repo.Esperimento]:
        chiesti.append((limite, scarto))
        return []

    monkeypatch.setattr(repo, "lista", _lista)
    c = _client()
    assert c.get("/api/lab/esperimenti?limite=50&scarto=100").status_code == 200
    assert chiesti == [(50, 100)]
    assert c.get("/api/lab/esperimenti?limite=5000").status_code == 422


def test_i_tentativi_di_un_esperimento(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _dettaglio(eid: int) -> repo.Esperimento | None:
        return _E if eid == 1 else None

    async def _tentativi(eid: int) -> list[repo.Tentativo]:
        return [
            repo.Tentativo(
                esperimento_id=eid,
                numero=2,
                stato="fallito",
                runner="lab:1:abc",
                iniziato_at=_ADESSO,
                finito_at=_ADESSO,
                cartella="reports/lab/1/2",
                commit_sha="83e835a",
                codice_uscita=-9,
                errore="uscito con -9",
                metriche=None,
                provenienza=None,
                risorse={"picco_gb": 2.9},
            )
        ]

    monkeypatch.setattr(repo, "dettaglio", _dettaglio)
    monkeypatch.setattr(repo, "tentativi", _tentativi)
    c = _client()
    [t] = c.get("/api/lab/esperimenti/1/tentativi").json()["tentativi"]
    assert (t["numero"], t["codice_uscita"], t["risorse"]) == (2, -9, {"picco_gb": 2.9})
    assert c.get("/api/lab/esperimenti/2/tentativi").status_code == 404
