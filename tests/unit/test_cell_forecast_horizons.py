"""La previsione della cella per orizzonte, per la scheda (#843).

Le cose facili da sbagliare: una riga non misurata non è un numero; una
scadenza senza riga è «sotto Moderato» solo se una corsa riuscita la copre,
altrimenti è «non lo so», mai calma.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api.endpoints import risk as risk_ep
from limen.data.repos import cell_forecast_repo
from limen.data.repos.cell_forecast_repo import compose_horizons

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
RUN = datetime(2026, 12, 10, 8, 20, tzinfo=UTC)


def _row(h: int, score: float, cls: str, measured: Any = None) -> dict[str, Any]:
    return {
        "horizon_h": h,
        "score": score,
        "class": cls,
        "measured": measured,
        "run_at": RUN,
        "target_at": RUN + timedelta(hours=h),
    }


def test_riga_misurata_porta_valore_e_classe() -> None:
    (s24, *_) = compose_horizons([_row(24, 0.61234, "High")], RUN, (24, 48, 72), NOW)
    assert s24["state"] == "forecast"
    assert (s24["score"], s24["level"], s24["measured"]) == (0.612, "High", True)
    assert s24["valid_at"] == (RUN + timedelta(hours=24)).isoformat()


def test_riga_non_misurata_non_ha_numero() -> None:
    (s24, *_) = compose_horizons([_row(24, 0.45, "Moderate", False)], RUN, (24, 48, 72), NOW)
    assert s24["state"] == "unmeasured"
    assert s24["measured"] is False
    assert s24["score"] is None and s24["level"] is None


def test_senza_riga_con_corsa_riuscita_e_sotto_moderato() -> None:
    _, s48, _ = compose_horizons([], RUN, (24, 48, 72), NOW)
    assert s48["state"] == "below"
    assert s48["score"] is None and s48["level"] is None
    assert s48["run_at"] == RUN.isoformat()


def test_senza_corsa_e_non_lo_so() -> None:
    steps = compose_horizons([], None, (24, 48, 72), NOW)
    assert [s["state"] for s in steps] == ["unknown"] * 3
    assert all(s["measured"] is None and s["score"] is None for s in steps)


def test_scadenza_gia_passata_non_e_sotto_moderato() -> None:
    vecchia = NOW - timedelta(hours=50)
    steps = compose_horizons([], vecchia, (24, 48, 72), NOW)
    assert [s["state"] for s in steps] == ["unknown", "unknown", "below"]


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    async def _horizons(**kwargs: Any) -> dict[str, Any]:
        seen.append(kwargs)
        return {"cell_id": kwargs["cell_id"], "hazard": kwargs["hazard"], "steps": []}

    monkeypatch.setattr(cell_forecast_repo, "cell_horizons", _horizons)
    return seen


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(risk_ep.router)
    return TestClient(app)


def test_endpoint(calls: list[dict[str, Any]]) -> None:
    r = _client().get("/api/cell/c-1/forecast-horizons?hazard=flood")
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "public, max-age=300"
    (c,) = calls
    assert c["cell_id"] == "c-1" and c["hazard"] == "flood"
    assert c["now"].tzinfo is not None


def test_endpoint_pericolo_predefinito(calls: list[dict[str, Any]]) -> None:
    assert _client().get("/api/cell/c-1/forecast-horizons").status_code == 200
    assert calls[0]["hazard"] == "landslide"


def test_endpoint_pericolo_sconosciuto(calls: list[dict[str, Any]]) -> None:
    assert _client().get("/api/cell/c-1/forecast-horizons?hazard=meteor").status_code == 422
    assert calls == []
