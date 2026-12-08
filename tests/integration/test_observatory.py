"""L'Osservatorio (#834) contro un PostgreSQL vero: registro, benchmark, report."""

from __future__ import annotations

import pytest

from limen.core import observatory
from limen.data.repos import esperimenti_repo as repo

pytestmark = pytest.mark.integration

_RUNNER = "lab:1:prova"

_METRICHE = {
    "pericolo": "landslide",
    "champion": "v1",
    "giorni_prova": ["2025-01-01", "2025-06-30", 181],
    "motori": {
        "v1": {
            "a_carico": {"verificabili": 10, "colti": 8, "carico": 0.1, "comuni_giorno": 1000},
            "recall_certa_a_carico": {"stima": 0.7, "basso": 0.5, "alto": 0.9},
        }
    },
    "gate": {},
    "confronti": {},
}


async def test_a_finished_benchmark_reaches_scoreboard_and_register(
    reset_db: None, pg_pool: object
) -> None:
    eid = await repo.aggiungi(
        repo.Nuova(nome="#826 frane", hazard="landslide", comando="benchmark", parametri={})
    )
    assert await repo.prendi_prossimo(_RUNNER, "/lab") is not None
    await repo.chiudi(eid, stato="finito", metriche=_METRICHE, report="# r", provenienza={})
    assert await repo.decidi(eid, "NO-GO", "campione piccolo")

    report = await observatory.load(engine="deterministic", mode="champion_only")

    assert report["degraded"] == []
    frane = next(h for h in report["hazards"] if h["hazard"] == "landslide")
    assert frane["live"] is None
    b = frane["benchmark"]
    assert b["experiment_id"] == eid and b["decision"] == "NO-GO"
    assert b["test_period"] == {"from": "2025-01-01", "to": "2025-06-30", "days": 181}
    assert b["engines"][0]["interval_hit_rate_lead"] == {
        "estimate": 0.7,
        "low": 0.5,
        "high": 0.9,
    }
    [e] = report["experiments"]
    assert e["metric"] == {"key": "hit_rate_lead_at_fixed_load", "value": 0.7}
    assert e["decision_note"] == "campione piccolo"
    assert e["report_url"] == f"/api/lab/esperimenti/{eid}/report"
