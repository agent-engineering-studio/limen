"""Comune REST endpoints — dispatch + 404 (repo stubbed, no DB)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api import dependencies
from limen.api.endpoints import comuni as comuni_ep
from limen.data.repos import comune_risk as comune_risk_repo
from limen.data.repos import edifici_repo, situation_repo


class _Cache:
    """``app_cache`` in memoria: la classifica passa da ``core.read_cache``."""

    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def get_json(self, key: str) -> Any | None:
        return self.store.get(key)

    async def set_json(self, key: str, value: Any, *, ttl_seconds: int) -> None:
        self.store[key] = value

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)


def _app(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    async def _stamp() -> str:
        return "sweep-1"

    monkeypatch.setattr(situation_repo, "read_stamp", _stamp)
    app = FastAPI()
    app.include_router(comuni_ep.router)
    cache = _Cache()
    app.dependency_overrides[dependencies._get_cache] = lambda: cache
    return app


_ROW = {
    "istat_code": "C001",
    "name": "Testville",
    "aoi_id": "it-test",
    "worst_hazard": "wildfire",
    "worst_class": "High",
    "max_score": 0.8,
    "n_cells": 2,
    "n_alert": 1,
    "counts": {"None": 0, "Low": 1, "Moderate": 0, "High": 1, "VeryHigh": 0},
    "exposure_rank": 0.9,
    "lon": 13.1,
    "lat": 46.5,
    "attention": 1.52,
    # I tre pericoli affiancati (migrazione 051): la riga li porta tutti,
    # anche quelli a zero.
    "hazards": {
        "landslide": {
            "class": "Moderate",
            "score": 0.44,
            "priority": 0.62,
            "n_cells": 2,
            "n_alert": 0,
        },
        "flood": {"class": "None", "score": 0.0, "priority": 0.0, "n_cells": 2, "n_alert": 0},
        "wildfire": {
            "class": "High",
            "score": 0.8,
            "priority": 1.52,
            "n_cells": 2,
            "n_alert": 1,
        },
    },
}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    async def _top(**kwargs: Any) -> list[dict[str, Any]]:
        return [_ROW]

    async def _detail(istat_code: str) -> dict[str, Any] | None:
        return {"comune": _ROW, "cells": []} if istat_code == "C001" else None

    monkeypatch.setattr(comune_risk_repo, "top_comuni", _top)
    monkeypatch.setattr(comune_risk_repo, "comune_detail", _detail)
    app = _app(monkeypatch)
    return TestClient(app)


def test_list_comuni(client: TestClient) -> None:
    body = client.get("/api/comuni?aoi=it-test&limit=10").json()
    assert body["comuni"][0]["worst_class"] == "High"
    assert body["comuni"][0]["counts"]["High"] == 1


def test_la_riga_porta_tutti_i_pericoli(client: TestClient) -> None:
    """Non più a pericolo unico: prima l'endpoint rifiutava con 404 qualunque
    pericolo diverso dalle frane, e la colonna mostrava un badge per dirlo."""
    riga = client.get("/api/comuni").json()["comuni"][0]
    assert set(riga["hazards"]) == {"landslide", "flood", "wildfire"}
    assert riga["hazards"]["flood"]["class"] == "None"
    assert riga["worst_hazard"] == "wildfire"


def test_la_ricerca_arriva_al_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Chi cerca il proprio comune deve trovarlo anche se è tranquillo: il
    termine va passato al repo, che senza di esso applicherebbe la soglia."""
    visti: dict[str, Any] = {}

    async def _top(**kwargs: Any) -> list[dict[str, Any]]:
        visti.update(kwargs)
        return []

    monkeypatch.setattr(comune_risk_repo, "top_comuni", _top)
    app = _app(monkeypatch)
    TestClient(app).get("/api/comuni?q=Avezzano")
    assert visti["query"] == "Avezzano"


def test_il_pericolo_scelto_arriva_al_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Scelto un pericolo nel quadro nazionale, la classifica si ordina su
    quello; senza, su tutti. Un nome fuori dall'enum è un 422."""
    visti: list[Any] = []

    async def _top(**kwargs: Any) -> list[dict[str, Any]]:
        visti.append(kwargs["hazard"])
        return []

    monkeypatch.setattr(comune_risk_repo, "top_comuni", _top)
    app = _app(monkeypatch)
    c = TestClient(app)
    c.get("/api/comuni?hazard=wildfire")
    c.get("/api/comuni")
    assert visti == ["wildfire", None]
    assert c.get("/api/comuni?hazard=vulcano").status_code == 422


def test_comune_detail_and_404(client: TestClient) -> None:
    assert client.get("/api/comune/C001").json()["comune"]["name"] == "Testville"
    assert client.get("/api/comune/NOPE").status_code == 404


def test_la_riga_porta_le_coordinate(client: TestClient) -> None:
    """Il centroide arriva fino alla risposta, o la mappa non si muove.

    Il campo c'era nel repo e non nel DTO, e `response_model` lo toglieva in
    silenzio: la colonna riceveva righe senza coordinate e cliccarle non
    faceva niente. Un campo che il repo produce e il DTO non dichiara sparisce
    senza un errore da nessuna parte, quindi lo verifica un test.
    """
    body = client.get("/api/comuni").json()["comuni"][0]
    assert body["lon"] == 13.1
    assert body["lat"] == 46.5


def test_il_confine_del_comune_arriva_con_il_riquadro(monkeypatch: pytest.MonkeyPatch) -> None:
    """Il bordo serve a evidenziare il comune, il riquadro a inquadrarlo
    intero: uno zoom fisso tagliava Roma e lasciava Atrani un puntino."""

    async def _geom(istat_code: str) -> dict[str, object] | None:
        if istat_code != "065011":
            return None
        return {
            "type": "Feature",
            "properties": {"istat_code": "065011", "name": "Atrani"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[14.6, 40.6], [14.61, 40.6], [14.61, 40.61], [14.6, 40.6]]],
            },
            "bbox": [14.6, 40.6, 14.61, 40.61],
        }

    monkeypatch.setattr(comune_risk_repo, "comune_geometry", _geom)
    app = _app(monkeypatch)

    with TestClient(app) as c:
        ok = c.get("/api/comune/065011/geometry")
        assert ok.status_code == 200
        assert ok.json()["bbox"] == [14.6, 40.6, 14.61, 40.61]
        assert ok.json()["properties"]["name"] == "Atrani"
        # I confini cambiano con un decreto, non con uno sweep.
        assert "max-age=86400" in ok.headers["cache-control"]
        assert c.get("/api/comune/999999/geometry").status_code == 404


class _ConnCheRegistra:
    """Una connessione finta: tiene l'SQL e i parametri, risponde vuoto."""

    def __init__(self) -> None:
        self.chiamate: list[tuple[str, tuple[Any, ...]]] = []

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        self.chiamate.append((sql, args))
        return []


@pytest.mark.parametrize("order", ["now", "forecast"])
async def test_il_codice_istat_trova_il_comune(monkeypatch: pytest.MonkeyPatch, order: str) -> None:
    """Chi scrive «063049» cerca Napoli per codice (#840): il termine va
    confrontato anche con `istat_code`, esatto, in entrambi gli ordini."""
    conn = _ConnCheRegistra()

    @asynccontextmanager
    async def _acquire() -> AsyncIterator[_ConnCheRegistra]:
        yield conn

    monkeypatch.setattr(comune_risk_repo, "acquire", _acquire)
    await comune_risk_repo.top_comuni(aoi_id=None, limit=5, query="063049", order=order)
    sql, args = conn.chiamate[0]
    assert "pc.istat_code = $3" in sql
    assert "pc.name ILIKE '%' || $3 || '%'" in sql
    assert args[2] == "063049"


def test_la_classifica_si_calcola_una_volta_per_sweep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stessi parametri e stesso sweep: il repo si interroga una volta sola, e
    la seconda risposta è identica alla prima."""
    chiamate: list[Any] = []

    async def _top(**kwargs: Any) -> list[dict[str, Any]]:
        chiamate.append(kwargs)
        return [_ROW]

    monkeypatch.setattr(comune_risk_repo, "top_comuni", _top)
    c = TestClient(_app(monkeypatch))
    prima = c.get("/api/comuni?limit=30").json()
    seconda = c.get("/api/comuni?limit=30").json()
    assert prima == seconda
    assert len(chiamate) == 1
    c.get("/api/comuni?limit=30&hazard=flood")
    assert len(chiamate) == 2


def test_un_calcolo_fallito_serve_l_ultimo_dichiarandolo_vecchio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Il calcolo nuovo fallisce: torna l'ultimo riuscito con `X-Limen-Stale`,
    mai una lista vuota che si leggerebbe «nessun comune sopra soglia»."""
    stato = {"rotto": False}

    async def _top(**kwargs: Any) -> list[dict[str, Any]]:
        if stato["rotto"]:
            raise TimeoutError("statement timeout")
        return [_ROW]

    monkeypatch.setattr(comune_risk_repo, "top_comuni", _top)
    c = TestClient(_app(monkeypatch))
    assert "X-Limen-Stale" not in c.get("/api/comuni?limit=30").headers

    async def _nuovo() -> str:
        return "sweep-2"

    monkeypatch.setattr(situation_repo, "read_stamp", _nuovo)
    stato["rotto"] = True
    r = c.get("/api/comuni?limit=30")
    assert r.status_code == 200
    assert r.headers["X-Limen-Stale"] == "true"
    assert r.headers["Cache-Control"] == "no-store"
    assert r.json()["comuni"][0]["istat_code"] == "C001"


def test_edifici_sensibili_non_caricati_e_comune_ignoto(monkeypatch: pytest.MonkeyPatch) -> None:
    """«Non caricato» si dichiara; un comune che non esiste è un 404."""

    async def per_comune(istat: str) -> dict[str, Any] | None:
        if istat != "072006":
            return None
        return {
            "disponibile": False,
            "caricato": None,
            "licenza": "ODbL",
            "attribuzione": "© OpenStreetMap contributors",
            "edifici": None,
            "classi": None,
        }

    monkeypatch.setattr(edifici_repo, "per_comune", per_comune)
    client = TestClient(_app(monkeypatch))
    risposta = client.get("/api/comune/072006/edifici-sensibili")
    assert risposta.status_code == 200
    assert risposta.json()["disponibile"] is False
    assert risposta.json()["edifici"] is None
    assert client.get("/api/comune/999999/edifici-sensibili").status_code == 404
