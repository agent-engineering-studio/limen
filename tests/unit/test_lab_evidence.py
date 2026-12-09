"""Il contratto di evidenza e il terzo esito dei controlli del laboratorio (#978)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from limen.cli import production_check
from limen.core import lab_checks as lc
from limen.core import lab_evidence as le
from limen.core import lab_review as lr
from limen.core.lab_decider import DeciderConfig, OutcomeInput, config, outcome_of
from limen.core.models.hazard import HazardType
from tests.unit.test_lab_review import _BASE, _item

_NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("esiti", "atteso"),
    [
        (("GO", "GO"), "GO"),
        (("GO", "inconclusive"), "inconclusive"),
        # Una violazione dimostrata vince su un criterio che non si misura.
        (("NO-GO", "inconclusive"), "NO-GO"),
        (("NO-GO", "GO"), "NO-GO"),
        ((), "inconclusive"),
    ],
)
def test_combine(esiti: tuple[le.Outcome, ...], atteso: str) -> None:
    criteri = [le.Criterion(f"c{i}", e, "motivo") for i, e in enumerate(esiti)]
    outcome, reasons = le.combine(criteri)
    assert outcome == atteso
    assert all(r.startswith("c") for r in reasons) or reasons == ["nessun criterio misurato"]


def test_the_evidence_block_is_versioned_and_keeps_reasons_per_criterion() -> None:
    doc = le.evidence(
        check="production-check:landslide",
        window_from=_NOW - timedelta(days=7),
        window_to=_NOW,
        civil_days="Europe/Rome",
        config=le.config_version([lc.config_path()]),
        release={"commit": "abc"},
        data={"events": "verifiche_eventi"},
        counts={"comuni_verifiable": 3},
        coverage={"days_evaluated": 7},
        exclusions=[{"kind": "forecast_run", "id": 9, "reason": "pioggia neutra"}],
        criteria=[
            le.Criterion("load", "NO-GO", "carico 12,0% oltre il 10%"),
            le.Criterion("anticipated", "inconclusive", "3 comuni verificabili"),
        ],
    )
    assert (doc["schema"], doc["version"]) == (le.SCHEMA, le.VERSION)
    assert doc["window"]["timezone"] == "UTC"
    assert doc["outcome"] == "NO-GO"
    assert doc["reasons"] == [
        "load: carico 12,0% oltre il 10%",
        "anticipated: 3 comuni verificabili",
    ]
    assert len(doc["config"][0]["sha256"]) == 64


@pytest.mark.parametrize(
    ("scritto", "letto"),
    [
        ("GO", "GO"),
        ("NO-GO", "NO-GO"),
        ("inconclusive", "inconclusive"),
        ("INCONCLUSIVE", "inconclusive"),
        (None, None),
    ],
)
def test_one_spelling_for_the_check_outcome(scritto: str | None, letto: str | None) -> None:
    assert lr.check_outcome(scritto) == letto


@pytest.mark.parametrize(
    ("gate", "status"),
    [("inconclusive", "pass"), ("GO", "pass"), ("NO-GO", "fail")],
)
def test_inconclusive_is_consistent_unless_a_gate_says_no(gate: str, status: str) -> None:
    m = replace(_BASE, metrics={"gate": {"outcome": gate}})
    assert _item(m, "decision_consistency", "INCONCLUSIVE")["status"] == status


def _experiment(decision: str, human: str | None, days: int) -> OutcomeInput:
    return OutcomeInput(
        kind="experiment",
        decision=decision,
        decided_at=_NOW - timedelta(days=days),
        human_decision=human,
    )


def test_an_inconclusive_by_the_decider_is_judged_like_go_and_no_go() -> None:
    cfg: DeciderConfig = config()
    smentita = outcome_of(_experiment("inconclusive", "GO", 1), now=_NOW, cfg=cfg)
    assert smentita is not None and smentita.outcome == "reverted"
    days = cfg.outcomes.experiment_window_days
    tenuta = outcome_of(_experiment("inconclusive", None, days), now=_NOW, cfg=cfg)
    assert tenuta is not None and tenuta.outcome == "confirmed"


def test_the_production_check_writes_the_evidence_block() -> None:
    m: dict[str, Any] = production_check.measure(
        hazard=HazardType.LANDSLIDE,
        start=_NOW - timedelta(days=3),
        end=_NOW,
        pairs=[],
        unattributable=[],
        comuni=0,
        load_gate={},
        load_with_faulty=None,
        runs=[],
        excluded={},
        faulty={},
        alert_days=None,
        alert_start_day=None,
        cfg=lc.config().production_check,
        release={"limen": "0.6", "commit": "abc", "model_versions": {}},
    )
    ev = m["evidence"]
    assert ev["outcome"] == m["outcome"] == "inconclusive"
    assert {c["name"] for c in ev["criteria"]} == {"load", "anticipated"}
    assert ev["release"]["commit"] == "abc"
    # Il gate che il decisore legge resta dov'era.
    assert lr.gate_readings(m) == {"indeterminate"}
