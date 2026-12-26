"""Le corse previsionali dallo storico (#843): fasce, scadenze, «non archiviato».

Le cose facili da sbagliare: il momento di validità viene dalla fascia della
corsa e non dall'adesso; una scadenza senza righe non è «Basso»; una
scadenza con sole righe non misurate non è un punteggio.
"""

from __future__ import annotations

import json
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
from limen.data.repos.forecast_runs_repo import componi_corse, fasce, stato_fascia
from limen.data.repos.forecast_schedule import (
    avvisi_per_comune_controllati,
    pericoli_scoperti,
    stato_corse_per_pericolo,
)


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


def _corsa(slot: datetime, stop: datetime, state: str = "rows") -> dict[str, Any]:
    return {"slot": slot, "stop": stop, "issued_at": slot + timedelta(minutes=1), "state": state}


def test_validita_e_righe_per_corsa() -> None:
    corse = [_corsa(_t(7, 8, 20), _t(7, 9)), _corsa(_t(6, 8, 20), _t(6, 14, 20))]
    righe = [
        _riga(_t(7, 8, 40), 24, 0.5, "Moderate"),
        _riga(_t(7, 8, 41), 24, 0.7, "High"),
        _riga(_t(6, 8, 30), 48, 0.6, "High"),
    ]
    out = componi_corse(corse, righe, (24, 48, 72))
    oggi, ieri = out
    assert oggi["issued_at"] == _t(7, 8, 21).isoformat()
    assert oggi["state"] == "rows"
    p24 = oggi["steps"][0]
    assert p24["valid_at"] == (_t(7, 8, 20) + timedelta(hours=24)).isoformat()
    assert (p24["score"], p24["level"], p24["stored"]) == (0.7, "High", True)
    # La riga di ieri resta nella corsa di ieri.
    assert oggi["steps"][1]["stored"] is False
    # Ieri a +48 h e oggi a +24 h valgono per lo stesso istante.
    assert ieri["steps"][1]["valid_at"] == p24["valid_at"]
    assert ieri["steps"][1]["level"] == "High"


def test_nessuna_riga_non_e_basso() -> None:
    out = componi_corse([_corsa(_t(7, 8, 20), _t(7, 9), "empty")], [], (24,))
    assert out[0]["state"] == "empty"
    passo = out[0]["steps"][0]
    assert passo["stored"] is False
    assert passo["score"] is None and passo["level"] is None
    # Non archiviato non è «non misurato»: sono due risposte diverse.
    assert passo["measured"] is True


def test_una_corsa_fallita_o_mancante_non_ha_scadenze() -> None:
    righe = [_riga(_t(7, 8, 40), 24, 0.5, "Moderate")]
    fallita, mancante = componi_corse(
        [
            _corsa(_t(7, 8, 20), _t(7, 9), "failed"),
            {"slot": _t(7, 2, 20), "stop": _t(7, 8, 20), "issued_at": None, "state": "missing"},
        ],
        righe,
        (24,),
    )
    # Le righe parziali di una corsa fallita non si confrontano.
    assert fallita["steps"] == [] and fallita["state"] == "failed"
    assert mancante["issued_at"] is None and mancante["state"] == "missing"


def test_sole_righe_non_misurate_non_danno_un_punteggio() -> None:
    righe = [
        _riga(_t(7, 8, 40), 24, 0.55, "Moderate", misurata=False),
        _riga(_t(7, 8, 40), 48, 0.4, "Moderate", misurata=None),
    ]
    passi = componi_corse([_corsa(_t(7, 8, 20), _t(7, 9))], righe, (24, 48))[0]["steps"]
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


def test_lo_stato_della_fascia_viene_dal_registro() -> None:
    partita, riga = _t(7, 8, 20), _t(7, 8, 30)
    # Riuscita senza righe: la frana v1.1 sotto Moderato ovunque, non «nessuna corsa».
    assert stato_fascia("ok", partita, None) == ("empty", partita)
    assert stato_fascia("ok", partita, riga) == ("rows", partita)
    assert stato_fascia("error", partita, riga) == ("failed", partita)
    # In corso: nessun esito ancora.
    assert stato_fascia("running", partita, None) is None
    # Registro assente: le righe bastano a dire che è girata; senza, manca.
    assert stato_fascia(None, None, riga) == ("rows", riga)
    assert stato_fascia(None, None, None) == ("missing", None)


def test_il_registro_per_pericolo_distingue_tre_stati() -> None:
    righe = [
        {
            "hazard": "landslide",
            "status": "ok",
            "started_at": _t(7, 8, 20),
            "finished_at": _t(7, 8, 40),
            "cells": 0,
        },
        {
            "hazard": "wildfire",
            "status": "error",
            "started_at": _t(7, 8, 41),
            "finished_at": _t(7, 8, 42),
            "cells": None,
        },
        {
            "hazard": "wildfire",
            "status": "ok",
            "started_at": _t(7, 2, 20),
            "finished_at": _t(7, 2, 50),
            "cells": 12,
        },
        {
            "hazard": "flood",
            "status": "ok",
            "started_at": _t(7, 8, 45),
            "finished_at": _t(7, 8, 50),
            "cells": 3,
        },
    ]
    stati = stato_corse_per_pericolo(righe)
    assert stati["landslide"]["state"] == "empty"
    assert stati["landslide"]["last_ok_at"] == _t(7, 8, 20).isoformat()
    # L'ultima fallita, ma la mappa mostra ancora quella riuscita prima.
    assert stati["wildfire"]["state"] == "failed"
    assert stati["wildfire"]["last_ok_at"] == _t(7, 2, 20).isoformat()
    assert stati["flood"]["state"] == "rows" and stati["flood"]["cells"] == 3


def _registro(hazard: str, status: str = "ok", completed: Any = None) -> dict[str, Any]:
    return {"hazard": hazard, "status": status, "completed": completed}


def test_una_corsa_senza_misure_non_e_una_previsione_calma() -> None:
    intera = {"24": ["a", "b"], "48": ["a", "b"]}
    righe = [
        _registro("landslide", completed=json.dumps(intera)),
        _registro("flood", completed={}),  # meteo giù: riuscita, niente di misurato
        _registro("wildfire", completed={"24": ["a", "b"], "48": ["a"]}),
        _registro("flood", completed=intera),  # una corsa prima: non conta più
    ]
    abilitati = ["landslide", "flood", "wildfire"]
    assert pericoli_scoperti(righe, abilitati, (24, 48), 2) == ["flood", "wildfire"]
    assert pericoli_scoperti([_registro("flood", "error", intera)], ["flood"], (24, 48), 2) == [
        "flood"
    ]
    assert pericoli_scoperti([], abilitati, (24, 48), 2) == abilitati
    # Senza sapere quante sono le regioni non si dichiara completo niente.
    assert pericoli_scoperti(righe, ["landslide"], (24, 48), 0) == ["landslide"]


def test_nessun_avviso_vale_solo_se_gli_avvisi_sono_stati_controllati() -> None:
    def riga(hazard: str, ora: int, spedisce: bool | None, status: str = "ok") -> dict[str, Any]:
        return {
            "hazard": hazard,
            "status": status,
            "started_at": _t(7, ora),
            "comune_notices": spedisce,
        }

    dal = _t(7, 2)
    due = ["landslide", "flood"]
    buone = [riga("landslide", 8, True), riga("flood", 8, True)]
    assert avvisi_per_comune_controllati(buone, due, dal) is True
    # Un recupero a mano dopo la corsa del worker non la cancella.
    assert avvisi_per_comune_controllati([riga("flood", 9, False), *buone], due, dal) is True
    for guasta in (
        riga("flood", 8, False),  # calcolata senza spedire
        riga("flood", 8, None),  # corsa di una versione precedente
        riga("flood", 1, True),  # worker fermo da allora
        riga("flood", 8, True, "error"),
    ):
        assert avvisi_per_comune_controllati([buone[0], guasta], due, dal) is False
    assert avvisi_per_comune_controllati([], [], dal) is False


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
