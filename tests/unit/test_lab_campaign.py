"""Le campagne a più fedeltà, la parte pura (#876)."""

from __future__ import annotations

from datetime import date

import pytest
from limen_ml import fidelity as fi
from pydantic import ValidationError

from limen.core import lab_broker
from limen.core import lab_campaign as lc

CAL = (date(1996, 1, 1), date(2019, 12, 24))
SEALED = date(2026, 12, 7)


def _c() -> lc.Campaign:
    return lc.campaign_for("landslide")


def test_the_landslide_campaign_is_the_rain_node_grid() -> None:
    c = _c()
    assert c.command == "backtest" and c.knob == "LIMEN_BACKTEST_RAIN_NODE_DEG"
    cands = lc.candidates(c)
    assert list(cands) == ["0.1", "0.15", "0.2", "0.25", "0.3", "0.35", "0.4", "0.45", "0.5"]
    assert cands["0.35"] == 0.35


def test_rungs_are_nested_and_cost_the_sum_of_their_subsets() -> None:
    lad = lc.ladder(_c(), calibration=CAL, sealed_from=SEALED)
    assert [f.name for f in lad.rungs] == ["screening", "regions", "calibration"]
    assert [f.cost for f in lad.rungs] == [2.5, 12.5, 22.0]
    assert lad.rungs[0].subsets == ("it-liguria:2019-01-01:2019-12-24",)
    assert set(lad.rungs[1].subsets) < set(lad.rungs[2].subsets)
    assert lad.holdout == frozenset()
    # Il budget dello YAML porta 9 candidati fino in fondo; random ne fa 4 pieni.
    assert fi.plan(lad, 9, eta=3, budget=_c().budget_hours) == [9, 3, 1]
    rnd = lc.ladder(_c(), calibration=CAL, sealed_from=SEALED, strategy="random")
    assert [f.name for f in rnd.rungs] == ["calibration"]
    assert fi.plan(rnd, 9, eta=3, budget=_c().budget_hours) == [4]


def test_a_subset_outside_calibration_or_in_the_sealed_period_is_refused() -> None:
    with pytest.raises(fi.HoldoutExposedError, match="it-liguria"):
        lc.ladder(_c(), calibration=(date(1996, 1, 1), date(2018, 12, 31)), sealed_from=None)
    with pytest.raises(fi.HoldoutExposedError):
        lc.ladder(_c(), calibration=CAL, sealed_from=date(2019, 12, 1))


def test_the_ladder_round_trips_through_json() -> None:
    lad = lc.ladder(_c(), calibration=CAL, sealed_from=SEALED)
    again = lc.ladder_from_dict(lc.ladder_to_dict(lad))
    assert again == lad and again.version == lad.version


def test_every_request_of_a_rung_passes_the_broker() -> None:
    c = _c()
    lad = lc.ladder(c, calibration=CAL, sealed_from=SEALED)
    reqs = lc.requests_for(c, "landslide", 0.15, lad.full, lab_broker.policy())
    assert set(reqs) == set(lad.full.subsets)
    for r in reqs.values():
        run, reasons = lab_broker.broker(
            r, today=date(2026, 12, 7), sealed_from=SEALED, p=lab_broker.policy()
        )
        assert run is not None, reasons
        assert run.parametri["LIMEN_BACKTEST_RAIN_NODE_DEG"] == "0.15"


@pytest.mark.parametrize(
    ("metrics", "expected"),
    [
        ({"per_comune": {"colti_carico": 3, "eventi": 12, "soglia_carico": 0.4}}, 0.25),
        ({"per_comune": {"colti_carico": 0, "eventi": 12, "soglia_carico": 0.4}}, 0.0),
        ({"per_comune": {"colti_carico": 0, "eventi": 12, "soglia_carico": None}}, None),
        ({"per_comune": {"colti_carico": 0, "eventi": 0, "soglia_carico": 0.4}}, None),
        ({"per_comune": None}, None),
        ({"per_comune": {"colti_carico": True, "eventi": 2, "soglia_carico": 0.4}}, None),
        ({}, None),
        (None, None),
    ],
)
def test_no_events_is_not_measured_not_zero(
    metrics: dict[str, object] | None, expected: float | None
) -> None:
    assert lc.subset_value(metrics, _c().metric) == expected


def test_the_real_cost_is_the_run_time() -> None:
    assert lc.run_hours(5400, 2.5) == 1.5
    assert lc.run_hours(None, 2.5) == 2.5


def test_a_knob_that_the_planner_cannot_move_is_refused() -> None:
    base = _c().model_dump()
    with pytest.raises(ValidationError, match="manopola"):
        lc.Campaign.model_validate({**base, "knob": "LIMEN_BACKTEST_HIGH_LEVEL"})
    with pytest.raises(ValidationError, match="backtest"):
        lc.Campaign.model_validate({**base, "command": "verifications-report"})
    rungs = base["rungs"]
    with pytest.raises(ValidationError, match="due volte"):
        lc.Campaign.model_validate({**base, "rungs": [*rungs, rungs[0]]})


def test_hazards_without_a_campaign_say_so() -> None:
    with pytest.raises(ValueError, match="nessuna campagna"):
        lc.campaign_for("flood")


def test_the_broker_kind_is_looked_up_not_assumed() -> None:
    c = _c()
    lad = lc.ladder(c, calibration=CAL, sealed_from=SEALED)
    renamed = lab_broker.policy().model_copy(update={"kinds": {"replay": "backtest"}})
    assert {r.kind for r in lc.requests_for(c, "landslide", 0.2, lad.full, renamed).values()} == {
        "replay"
    }
    none = lab_broker.policy().model_copy(update={"kinds": {}})
    with pytest.raises(ValueError, match="nessun tipo"):
        lc.requests_for(c, "landslide", 0.2, lad.full, none)
