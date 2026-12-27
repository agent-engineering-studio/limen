"""Il collaudo delle previsioni su dati sintetici (#1048, SC-003)."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Literal

import pytest

from limen.core import benchmark as bm
from limen.core import forecast_acceptance as fa
from limen.core.models.hazard import HazardType

FIRST = date(2027, 1, 1)
DAYS = [FIRST + timedelta(days=k) for k in range(59)]
COMUNI = [f"{n:06d}" for n in range(200)]
START = datetime(2027, 1, 1, 23, tzinfo=UTC)
BEFORE = [START - timedelta(hours=h) for h in fa.HORIZONS]


def _inputs(kind: Literal["perfect", "random", "constant", "ahead"]) -> fa.AcceptanceInputs:
    rng = random.Random(7)
    events = tuple(
        fa.AcceptanceEvent(
            slug=f"e{k}",
            day=DAYS[(k * 7) % len(DAYS)],
            season="inverno",
            episode=f"ep{k % 12}",
            comuni=(COMUNI[k],),
            outlets=2,
            period="esercizio",
            reviewed_ok=True,
        )
        for k in range(36)
    )
    true = {(e.comuni[0], e.day) for e in events}
    days: dict[str, dict[date, fa.DayState]] = {c: {} for c in COMUNI}
    for k, c in enumerate(COMUNI):
        for d in DAYS:
            state: fa.DayState = "alert" if (c, d) in true else "calm"
            if kind == "random":
                state = "alert" if rng.random() < 0.08 else "calm"
            elif kind == "constant":
                state = "alert" if k < 18 or (c, d) in true else "calm"
            elif kind == "ahead":
                state = "late"
            days[c][d] = state
    i = fa.AcceptanceInputs(
        hazard=HazardType.LANDSLIDE,
        events=events,
        days=days,
        totals=Counter(s for per_day in days.values() for s in per_day.values()),
        season_of=dict.fromkeys(DAYS, "inverno"),
        residuals=[0.0, 0.0004],
        second_count=None,
        protocol=bm.protocollo().model_copy(update={"repliche": 200}),
    )
    return replace(i, second_count=fa.count(i))


def _of(r: fa.AcceptanceResult, name: str) -> str:
    return next(c.outcome for c in r.criteria if c.name == name)


def test_a_perfect_forecast_is_a_go() -> None:
    r = fa.evaluate(_inputs("perfect"))
    assert r.outcome == "GO", r.reasons
    assert r.hit_rate.stima == 1.0
    assert r.base_rate is not None and r.base_rate < 0.01


def test_a_random_forecast_is_a_no_go() -> None:
    r = fa.evaluate(_inputs("random"))
    assert r.outcome == "NO-GO"
    assert _of(r, "hit_rate") == "NO-GO" and _of(r, "alert_load") == "GO"


def test_a_forecast_that_looks_ahead_is_a_no_go() -> None:
    r = fa.evaluate(_inputs("ahead"))
    assert r.outcome == "NO-GO"
    assert _of(r, "forecast_before_event") == "NO-GO"


def test_always_alerting_the_same_places_is_chance() -> None:
    i = _inputs("constant")
    # Solo gli eventi nei posti sempre in allerta: tutti colti, a qualunque data.
    i = replace(i, events=i.events[:18], protocol=i.protocol.model_copy(update={"min_events": 18}))
    r = fa.evaluate(replace(i, second_count=fa.count(i)))
    assert r.hit_rate.stima == 1.0
    assert _of(r, "better_than_chance") == "NO-GO" and r.outcome == "NO-GO"


def test_too_few_events_are_inconclusive_even_when_all_missed() -> None:
    i = _inputs("ahead")
    i = replace(i, events=i.events[:5])
    assert fa.evaluate(replace(i, second_count=fa.count(i))).outcome == "inconclusive"


@pytest.mark.parametrize(
    ("change", "name", "expected"),
    [
        ({"reviewed_ok": None}, "sources", "inconclusive"),
        ({"reviewed_ok": False}, "sources", "NO-GO"),
        ({"outlets": 1}, "sources", "NO-GO"),
        ({"period": "calibrazione"}, "events_not_used_to_tune", "NO-GO"),
    ],
)
def test_one_bad_event_stops_the_go(change: dict[str, object], name: str, expected: str) -> None:
    i = _inputs("perfect")
    r = fa.evaluate(replace(i, events=(replace(i.events[0], **change), *i.events[1:])))  # type: ignore[arg-type]
    assert _of(r, name) == expected == r.outcome


def test_a_different_second_count_or_score_stops_the_go() -> None:
    i = _inputs("perfect")
    assert i.second_count is not None
    other = {**i.second_count, "events_caught": 35}
    assert _of(fa.evaluate(replace(i, second_count=other)), "second_count") == "NO-GO"
    assert _of(fa.evaluate(replace(i, second_count=None)), "second_count") == "inconclusive"
    assert _of(fa.evaluate(replace(i, residuals=[0.002])), "scores_recomputed") == "NO-GO"
    assert _of(fa.evaluate(replace(i, residuals=None)), "scores_recomputed") == "inconclusive"


def test_a_partly_measured_day_is_never_calm() -> None:
    assert fa.comune_day([False, None, False], BEFORE, START) == "not_measured"
    # Nemmeno quando le altre avvisano: gonfierebbe i colti.
    assert fa.comune_day([True, None, False], BEFORE, START) == "not_measured"
    assert fa.comune_day([True, False], BEFORE[:2], START) == "not_measured"
    assert fa.comune_day([False, False, False], BEFORE, START) == "calm"
    late = [START, *BEFORE[1:]]
    assert fa.comune_day([True, False, False], late, START) == "late"
    assert fa.comune_day([True, True, False], late, START) == "alert"


def test_the_review_sample_is_everything_up_to_thirty_then_fixed() -> None:
    events = _inputs("perfect").events
    assert len(fa.events_to_review(events[:30], 345)) == 30
    first = fa.events_to_review(events, 345)
    assert len(first) == 30 and first == fa.events_to_review(reversed(events), 345)
