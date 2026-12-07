"""Le corse previsionali dallo storico (#843): fasce, scadenze, «non archiviato».

Le cose facili da sbagliare: il momento di validità viene dalla fascia della
corsa e non dall'adesso; una scadenza senza righe non è «Basso»; una
scadenza con sole righe non misurate non è un punteggio.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api import dependencies
from limen.api.endpoints import comuni as comuni_ep
from limen.api.endpoints import risk as risk_ep
from limen.data.repos import forecast_runs_repo
from limen.data.repos.forecast_runs_repo import componi_corse, fasce


def _t(giorno: int, ora: int, minuto: int = 0) -> datetime:
    return datetime(2026, 12, giorno, ora, minuto, tzinfo=UTC)


def test_le_fasce_seguono_le_ore_della_corsa() -> None:
    tutte = fasce(_t(7, 9, 5), [2, 8, 14, 20], 20, 5)
    assert [a for a, _ in tutte] == [
        _t(7, 8, 20),
        _t(7, 2, 20),
        _t(6, 20, 20),
        _t(6, 14, 20),
        _t(6, 8, 20),
    ]
    # La più recente si chiude adesso, le altre all'inizio della successiva.
    assert tutte[0][1] == _t(7, 9, 5)
    assert tutte[1][1] == _t(7, 8, 20)


def test_prima_dell_ora_della_corsa_la_fascia_e_di_ieri() -> None:
    tutte = fasce(_t(7, 2, 10), [2, 8, 14, 20], 20, 1)
    assert tutte[0][0] == _t(6, 20, 20)


def _riga(quando: datetime, h: int, score: float, classe: str, misurata: Any = True) -> dict:
    return {
        "computed_at": quando,
        "horizon": f"+{h}h",
        "score": score,
        "class": classe,
        "measured": misurata,
    }


def test_validita_e_righe_per_corsa() -> None:
    corse = [(_t(7, 8, 20), _t(7, 8, 25)), (_t(6, 8, 20), _t(6, 8, 24))]
    righe = [
        _riga(_t(7, 8, 40), 24, 0.5, "Moderate"),
        _riga(_t(7, 8, 41), 24, 0.7, "High"),
        _riga(_t(6, 8, 30), 48, 0.6, "High"),
    ]
    out = componi_corse(corse, righe, (24, 48, 72))
    oggi, ieri = out
    assert oggi["issued_at"] == _t(7, 8, 25).isoformat()
    p24 = oggi["steps"][0]
    assert p24["valid_at"] == (_t(7, 8, 20) + timedelta(hours=24)).isoformat()
    assert (p24["score"], p24["level"], p24["stored"]) == (0.7, "High", True)
    # La riga di ieri resta nella corsa di ieri.
    assert oggi["steps"][1]["stored"] is False
    # Ieri a +48 h e oggi a +24 h valgono per lo stesso istante.
    assert ieri["steps"][1]["valid_at"] == p24["valid_at"]
    assert ieri["steps"][1]["level"] == "High"


def test_nessuna_riga_non_e_basso() -> None:
    out = componi_corse([(_t(7, 8, 20), _t(7, 8, 25))], [], (24,))
    passo = out[0]["steps"][0]
    assert passo["stored"] is False
    assert passo["score"] is None and passo["level"] is None
    # Non archiviato non è «non misurato»: sono due risposte diverse.
    assert passo["measured"] is True


def test_sole_righe_non_misurate_non_danno_un_punteggio() -> None:
    righe = [
        _riga(_t(7, 8, 40), 24, 0.55, "Moderate", misurata=False),
        _riga(_t(7, 8, 40), 48, 0.4, "Moderate", misurata=None),
    ]
    passi = componi_corse([(_t(7, 8, 20), _t(7, 8, 25))], righe, (24, 48))[0]["steps"]
    assert passi[0] == {
        "horizon_h": 24,
        "valid_at": (_t(7, 8, 20) + timedelta(hours=24)).isoformat(),
        "stored": True,
        "measured": False,
        "score": None,
        "level": None,
    }
    # NULL è storico: si legge come misurato.
    assert passi[1]["measured"] is True and passi[1]["score"] == 0.4


@pytest.fixture
def chiamate(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    viste: list[dict[str, Any]] = []

    async def _runs(**kwargs: Any) -> dict[str, Any]:
        viste.append(kwargs)
        return {"hazard": kwargs["hazard"], "stored_from": "Moderate", "runs": []}

    monkeypatch.setattr(forecast_runs_repo, "forecast_runs", _runs)
    return viste


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(comuni_ep.router)
    app.include_router(risk_ep.router)
    deps = SimpleNamespace(
        settings=SimpleNamespace(
            scheduler=SimpleNamespace(forecast_cells_hours_utc=[2, 14], forecast_cells_minute=5)
        )
    )
    app.dependency_overrides[dependencies._get_deps] = lambda: deps
    return TestClient(app)


def test_endpoint_comune(chiamate: list[dict[str, Any]]) -> None:
    r = _client().get("/api/comune/077014/forecast-runs?hazard=wildfire")
    assert r.status_code == 200
    assert r.json()["stored_from"] == "Moderate"
    assert r.headers["Cache-Control"] == "public, max-age=300"
    (c,) = chiamate
    assert c["istat_code"] == "077014" and c["hazard"] == "wildfire"
    # Le ore vengono dalla configurazione dello scheduler, non dal codice.
    assert c["ore_utc"] == [2, 14] and c["minuto"] == 5
    assert c["adesso"].tzinfo is not None


def test_endpoint_cella(chiamate: list[dict[str, Any]]) -> None:
    r = _client().get("/api/cell/c-1/forecast-runs")
    assert r.status_code == 200
    (c,) = chiamate
    assert c["cell_id"] == "c-1" and c["hazard"] == "landslide"


def test_pericolo_sconosciuto_rifiutato(chiamate: list[dict[str, Any]]) -> None:
    assert _client().get("/api/comune/077014/forecast-runs?hazard=meteor").status_code == 422
    assert chiamate == []
