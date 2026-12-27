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


def test_many_unmeasured_events_stop_the_go_a_few_do_not() -> None:
    i = _inputs("perfect")
    lost = tuple(replace(i.events[0], slug=f"x{k}", comuni=("999999",)) for k in range(300))
    for extra, expected in ((lost, "inconclusive"), (lost[:2], "GO")):
        more = replace(i, events=(*i.events, *extra))
        r = fa.evaluate(replace(more, second_count=fa.count(more)))
        assert r.hit_rate.stima == 1.0
        assert _of(r, "coverage") == expected == r.outcome


def test_a_wrong_event_outside_the_sample_counts() -> None:
    i = _inputs("perfect")
    out = next(e for e in i.events if e.slug not in fa.events_to_review(i.events, i.protocol.seme))
    events = tuple(replace(e, reviewed_ok=False) if e is out else e for e in i.events)
    assert _of(fa.evaluate(replace(i, events=events)), "sources") == "NO-GO"


async def test_a_score_just_under_the_landslide_ceiling_is_recomputed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.cli import forecast_acceptance as cli
    from limen.core.models.hazard import HazardType
    from limen.core.scoring.regional_thresholds import load_hazard_thresholds

    t = load_hazard_thresholds(HazardType.LANDSLIDE)
    gate = t.cancello_innesco
    assert gate is not None

    def row(score: float) -> dict[str, object]:
        # Cinque millesimi sopra il tetto, senza pioggia: il motore si ferma al tetto.
        s = (gate.tetto + 0.005) / t.weights.static
        terms = dict.fromkeys(
            ("api_factor", "caine_norm", "caine_excess", "snow_factor", "soil_factor"), 0.0
        )
        static = dict.fromkeys(("pai", "slope", "susc_ispra", "iffi_density", "litho_weight"), 0.0)
        parts = dict.fromkeys(("m", "e", "f", "h"), 0.0)
        factors = {"s": s, **parts, "meteo_terms": terms, "static_terms": static}
        return {"factors": factors, "score": score}

    async def _stored(*_: object) -> list[dict[str, object]]:
        return [row(gate.tetto), row(gate.tetto - 0.02)]

    monkeypatch.setattr(cli.quality_checks_repo, "stored_scores", _stored)
    right, wrong = await cli._residuals(HazardType.LANDSLIDE, date(2027, 1, 1)) or []
    assert right <= fa.SCORE_TOLERANCE < wrong


def test_outlets_are_counted_by_name_not_by_site() -> None:
    from limen.cli.forecast_acceptance import outlets

    google = "https://news.google.com/rss/articles/"
    assert outlets([{"testata": "ANSA", "url": google}, {"testata": "Rai", "url": google}]) == 2
    two_sites = ("https://bari.repubblica.it/a", "https://repubblica.it/b")
    assert outlets([{"testata": "la Repubblica", "url": u} for u in two_sites]) == 1
    assert outlets([{"testata": "ANSA"}, {"ente": "Vigili del Fuoco"}]) == 2
    assert outlets([{"url": google}, {"url": google}]) == 0
    copied = "Frana sulla statale 18, strada chiusa"
    assert outlets([{"testata": t, "titolo": copied} for t in ("ANSA", "ANSA.it")]) == 1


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
