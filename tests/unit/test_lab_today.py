"""La proiezione pubblica della vista «Oggi» del laboratorio (#993)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from limen.core import lab_maturity, lab_today
from limen.lab_api import letture

_NOW = datetime(2026, 12, 10, 8, tzinfo=UTC)


def _version_evidence() -> dict[str, Any]:
    return {
        "params": {"cutoff": 0.42, "aggregation": "day"},
        "benchmark_gate": {"outcome": "GO", "note": "testo libero"},
        "active_params": None,
        "policy_checks": {"gate": True, "cadence": True, "prospective": None, "ignoto": False},
        "prospective": {
            "events": 12,
            "episodes": 7,
            "lead_recall": 0.7,
            "reference_lead_recall": 0.6,
            "load": None,
            "reference_load": 0.03,
            "spesa_usd": 3.2,
            "note": "testo",
        },
    }


def test_versione_prende_solo_le_chiavi_note() -> None:
    out = lab_today.decision_summary("parameter_version", _version_evidence(), 0.9, 0.6)
    assert out["before_after"] == {
        "events": 12,
        "episodes": 7,
        "lead_recall": 0.7,
        "reference_lead_recall": 0.6,
        "load": None,
        "reference_load": 0.03,
    }
    assert out["checks"] == [
        {"id": "gate", "passed": True},
        {"id": "cadence", "passed": True},
        {"id": "prospective", "passed": None},
    ]
    assert out["confidence_level"] == "high"
    testo = json.dumps(out)
    for vietato in ("testo", "spesa", "cutoff", "aggregation", "ignoto", "note"):
        assert vietato not in testo


def test_valore_mancante_o_non_numerico_e_null_mai_zero() -> None:
    ev = {"prospective": {"events": "dodici", "lead_recall": True, "load": float("nan")}}
    out = lab_today.before_after("parameter_version", ev)
    assert set(out.values()) == {None}
    assert lab_today.before_after("parameter_version", None) == dict.fromkeys(
        lab_today.BEFORE_AFTER_KEYS
    )
    assert set(lab_today.before_after("planner_proposal", _version_evidence()).values()) == {None}


def test_esperimento_metriche_e_revisione_in_whitelist() -> None:
    ev = {
        "command": "tune-alert-rule",
        "description": "una descrizione",
        "metrics": {
            "metriche.baseline.lead_recall": 0.5,
            "metriche.baseline.load": 0.04,
            "metriche.best.objectives.lead_recall": 0.6,
            "metriche.best.objectives.load": 0.035,
            "metriche.per_comune.eventi": 40,
            "metriche.manifest": "tune_landslide_abc.manifest.json",
        },
        "review": [
            {"id": "base_rate", "status": "pass", "note": "ok", "evidence": ["x"]},
            {"id": "alert_load", "status": "fail", "note": "manca"},
            {"id": "provenance", "status": "not_applicable"},
            {"id": "regola_ignota", "status": "pass"},
            "spazzatura",
        ],
    }
    out = lab_today.decision_summary("experiment", ev, None, 0.6)
    assert out["before_after"] == {
        "events": 40,
        "episodes": None,
        "lead_recall": 0.6,
        "reference_lead_recall": 0.5,
        "load": 0.035,
        "reference_load": 0.04,
    }
    assert out["checks"] == [
        {"id": "base_rate", "passed": True},
        {"id": "alert_load", "passed": False},
    ]
    assert out["confidence_level"] is None
    assert "manifest" not in json.dumps(out) and "descrizione" not in json.dumps(out)


@pytest.mark.parametrize(
    ("c", "level"), [(0.0, "low"), (0.59, "low"), (0.6, "medium"), (0.79, "medium"), (0.8, "high")]
)
def test_tre_livelli_di_confidenza(c: float, level: str) -> None:
    assert lab_today.confidence_level(c, 0.6) == level


def test_stati_per_pericolo_e_passaggi() -> None:
    versions = [
        {
            "id": 1,
            "hazard": "landslide",
            "status": "active",
            "activated_at": "2026-12-08T00:00:00+00:00",
        },
        {
            "id": 2,
            "hazard": "flood",
            "status": "active",
            "activated_at": "2026-10-01T00:00:00+00:00",
        },
        {"id": 3, "hazard": "landslide", "status": "proposed", "activated_at": None},
        {
            "id": 4,
            "hazard": "wildfire",
            "status": "rolled_back",
            "activated_at": "2026-11-01T00:00:00+00:00",
        },
    ]
    proposals = [
        {"hazard": "wildfire", "state": "proposta"},
        {"hazard": "wildfire", "state": "rifiutata"},
    ]
    runs = [{"hazard": "landslide", "state": "in_corso"}, {"hazard": None, "state": "in_coda"}]
    states = lab_today.hazard_states(["landslide", "flood", "wildfire"], versions, proposals, runs)
    assert states == [
        {
            "hazard": "landslide",
            "active": {"id": 1, "activated_at": "2026-12-08T00:00:00+00:00"},
            "approved": 1,
            "pending": 1,
            "trial": 1,
        },
        {
            "hazard": "flood",
            "active": {"id": 2, "activated_at": "2026-10-01T00:00:00+00:00"},
            "approved": 1,
            "pending": 0,
            "trial": 0,
        },
        {"hazard": "wildfire", "active": None, "approved": 0, "pending": 1, "trial": 0},
    ]
    assert lab_today.pipeline(versions, proposals, runs, observation_days=14, now=_NOW) == {
        "idea": 1,
        "trial": 2,
        "checks": 1,
        "observation": 1,
        "service": 1,
    }


def test_serie_mensile_non_cumulata_e_mese_vuoto_non_misurato() -> None:
    cfg = lab_maturity.config()
    months = lab_today.last_months(_NOW, 3)
    assert months == ["2026-10", "2026-11", "2026-12"]
    assert lab_today.last_months(datetime(2026, 1, 5, tzinfo=UTC), 2) == ["2025-12", "2026-01"]
    preso = lab_maturity.Outcome("anticipata", 6, None)
    mancato = lab_maturity.Outcome("mancato", None, "Moderate")
    rows = lab_today.monthly_hits(
        [
            (datetime(2026, 10, 3, tzinfo=UTC), preso),
            (datetime(2026, 10, 9, tzinfo=UTC), mancato),
            (datetime(2026, 12, 1, tzinfo=UTC), mancato),
        ],
        months,
        cfg,
    )
    assert [r["events"] for r in rows] == [2, 0, 1]
    assert rows[0]["hits"] == 1 and rows[0]["hit_rate"] == 0.5
    assert rows[1]["hit_rate"] is None and rows[1]["base_rate"] is None
    assert rows[1]["lift"] is None
    assert rows[2]["hit_rate"] == 0.0
    assert rows[0]["base_rate"] == 0.5 and rows[0]["lift"] == 1.0
    # Caso zero e qualcosa preso: rapporto infinito, che in JSON diventa null.
    solo = lab_today.monthly_hits([(datetime(2026, 12, 2, tzinfo=UTC), preso)], ["2026-12"], cfg)
    assert solo[0]["base_rate"] == 0.0 and solo[0]["lift"] is None


async def test_letture_ai_decisions_toglie_le_prove(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.data.repos import lab_ai_decisions_repo

    async def fake(limit: int, *, evidence: bool = False) -> list[dict[str, Any]]:
        assert evidence
        return [
            {
                "id": 1,
                "subject_kind": "parameter_version",
                "decision": "activate",
                "confidence": 0.7,
                "evidence": _version_evidence(),
            }
        ]

    monkeypatch.setattr(lab_ai_decisions_repo, "recent", fake)
    rows = await letture.ai_decisions(5)
    assert "evidence" not in rows[0]
    assert rows[0]["summary"]["before_after"]["lead_recall"] == 0.7
    assert rows[0]["summary"]["confidence_level"] == "medium"


_MONTHS = ["2026-10", "2026-11", "2026-12"]


def _fa(
    days: list[tuple[str, date]],
    events: list[tuple[str, datetime]],
    *,
    measured: dict[str, int] | None = None,
    now: datetime = _NOW,
    months: list[str] = _MONTHS,
) -> list[dict[str, Any]]:
    return lab_today.false_alarms_monthly(
        days,
        {"2026-12": 100} if measured is None else measured,
        events,
        months,
        now=now,
        window_hours=72,
        lag_hours=48,
    )


def test_a_month_without_measured_days_is_not_measured_never_zero() -> None:
    out = _fa([], [], measured={"2026-11": 0, "2026-12": 30})
    for month in out[:2]:
        assert {k: v for k, v in month.items() if k != "month"} == dict.fromkeys(
            ("measured_days", "alerts", "false_alarms", "pending", "share")
        )
    # Misurato e senza allerte: zero vero, ma nessuna quota.
    assert out[2] == {
        "month": "2026-12",
        "measured_days": 30,
        "alerts": 0,
        "false_alarms": 0,
        "pending": 0,
        "share": None,
    }


def test_an_event_in_the_comune_within_the_window_confirms_the_alert() -> None:
    now = datetime(2026, 12, 20, tzinfo=UTC)
    days = [
        ("001", date(2026, 12, 8)),  # evento due giorni dopo: confermata
        ("002", date(2026, 12, 8)),  # evento in un altro comune: inutile
        ("003", date(2026, 12, 8)),  # evento oltre la finestra: inutile
        ("004", date(2026, 12, 8)),  # evento il giorno prima: inutile
        ("005", date(2026, 12, 15)),  # finestra chiusa, ritardo no: da giudicare
        ("006", date(2026, 12, 18)),  # finestra aperta ma evento già arrivato: confermata
    ]
    events = [
        ("001", datetime(2026, 12, 10, 12, tzinfo=UTC)),
        ("999", datetime(2026, 12, 8, 12, tzinfo=UTC)),
        ("003", datetime(2026, 12, 14, tzinfo=UTC)),
        ("004", datetime(2026, 12, 7, 12, tzinfo=UTC)),
        ("006", datetime(2026, 12, 18, 12, tzinfo=UTC)),
    ]
    [dec] = _fa(days, events, now=now, months=["2026-12"])
    assert dec == {
        "month": "2026-12",
        "measured_days": 100,
        "alerts": 5,
        "false_alarms": 3,
        "pending": 1,
        "share": 0.6,
    }


def test_the_alert_day_is_the_italian_day() -> None:
    # 8 dicembre italiano = dal 7 dicembre 23:00 UTC: un evento alle 23:30 UTC del 7 conta.
    [dec] = _fa(
        [("001", date(2026, 12, 8))],
        [("001", datetime(2026, 12, 7, 23, 30, tzinfo=UTC))],
        now=datetime(2026, 12, 20, tzinfo=UTC),
        months=["2026-12"],
    )
    assert dec["false_alarms"] == 0


def test_trials_end_runs_one_after_another() -> None:
    runs = [
        {
            "state": "in_corso",
            "command": "backtest",
            "progress": 0.75,
            "started_at": (_NOW - timedelta(hours=3)).isoformat(),
        },
        {"state": "in_coda", "command": "backtest", "progress": None, "started_at": None},
        {"state": "in_coda", "command": "nuovo", "progress": None, "started_at": None},
        {"state": "fallito", "command": "backtest", "progress": None, "started_at": None},
    ]
    out = lab_today.trials_end(runs, {"backtest": 6.0}, _NOW)
    # 1 ora alla corsa in corso (3 h per il 75 %), 6 alla mediana della coda.
    assert out == {"at": (_NOW + timedelta(hours=7)).isoformat(), "runs": 3, "unestimated": 1}


def test_trials_end_without_progress_uses_the_median_and_never_goes_negative() -> None:
    late = {
        "state": "in_corso",
        "command": "backtest",
        "progress": None,
        "started_at": (_NOW - timedelta(hours=9)).isoformat(),
    }
    assert lab_today.trials_end([late], {"backtest": 6.0}, _NOW)["at"] == _NOW.isoformat()
    assert lab_today.trials_end([late], {}, _NOW) == {"at": None, "runs": 1, "unestimated": 1}
    assert lab_today.trials_end([], {}, _NOW) == {"at": None, "runs": 0, "unestimated": 0}


@pytest.mark.parametrize("level", ["cell", "comune"])
def test_the_applications_note_follows_the_alert_level(level: str) -> None:
    nota = letture.NOTA_APPLICAZIONI[level]
    assert ("non cambiano" in nota) is (level == "cell")
