"""La conferma della regola attiva dopo l'attivazione e il rollback automatico (#884)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from limen.cli import active_health as cmd
from limen.core import benchmark as bm
from limen.core import prospective_shadow as ps
from limen.core.comune_alerts import AlertRuleParams
from limen.core.models.hazard import HazardType
from limen.data.repos.lab_parameters_repo import ActiveVersionChangedError, ParameterVersion

ROME = ZoneInfo("Europe/Rome")
DAY0 = date(2026, 12, 1)
ACTIVATED = datetime.combine(DAY0 - timedelta(days=1), time(12), tzinfo=ROME)
TODAY = DAY0 + timedelta(days=10)

PREVIOUS = AlertRuleParams(aggregation="day", window_days=1, decay=0.5, cutoff=0.3)
SEES_PRECURSOR = PREVIOUS
MISSES_PRECURSOR = AlertRuleParams(aggregation="day", window_days=1, decay=0.5, cutoff=0.5)
EVERYTHING = AlertRuleParams(aggregation="day", window_days=1, decay=0.5, cutoff=0.05)


def _scenario(n_events: int, episodes: int) -> tuple[Any, list[bm.EventoVero]]:
    """Ogni comune con un evento ha 0,4 il giorno prima: la soglia 0,3 lo vede, la 0,5 no."""
    series: dict[str, dict[date, float | None]] = {}
    events: list[bm.EventoVero] = []
    span = [DAY0 + timedelta(days=k) for k in range(-6, 10)]
    for i in range(n_events):
        c = f"E{i:03d}"
        d = DAY0 + timedelta(days=2 + i % 8)
        series[c] = {g: (0.4 if g == d - timedelta(days=1) else 0.1) for g in span}
        events.append(bm.EventoVero(c, d, f"ep{i % episodes}", "Liguria", "inverno"))
    for i in range(1000):
        series[f"C{i:03d}"] = dict.fromkeys(span, 0.1)
    return series, events


def _states(series: Any, rule: AlertRuleParams) -> dict[str, dict[date, bool | None]]:
    """Quello che limen-core avrebbe scritto con ``rule`` dal primo giorno dopo l'attivazione."""
    out = ps.production_transform(series, rule)
    return {
        c: {d: (None if v is None else v >= rule.cutoff) for d, v in pg.items() if d >= DAY0}
        for c, pg in out.items()
    }


def _version(vid: int, params: AlertRuleParams, *, previous_id: int | None = None) -> Any:
    return ParameterVersion(
        id=vid,
        hazard="landslide",
        kind="alert_rule",
        params=params.model_dump(),
        params_sha256="x",
        status="active",
        source_experiment_id=1,
        gate={"outcome": "GO"},
        previous_id=previous_id,
        created_at=ACTIVATED - timedelta(days=3),
        activated_at=ACTIVATED,
        ended_at=None,
    )


class _Calls:
    def __init__(self) -> None:
        self.rollbacks: list[dict[str, Any]] = []


def _patch(
    monkeypatch: pytest.MonkeyPatch,
    *,
    active: Any,
    states: Any,
    series: Any,
    events: list[bm.EventoVero],
    previous: Any = None,
    cas_fails: bool = False,
) -> _Calls:
    calls = _Calls()

    async def get_active(_h: str, _k: str) -> Any:
        return active

    async def by_id(_i: int) -> Any:
        return previous

    async def rollback(hazard: str, kind: str, **kw: Any) -> int | None:
        if cas_fails:
            raise ActiveVersionChangedError("attiva 99, attesa 7")
        calls.rollbacks.append({"hazard": hazard, "kind": kind, **kw})
        return None if active is None else active.previous_id

    async def version_states(*_a: Any) -> Any:
        return states

    async def day_series(*_a: Any) -> Any:
        return series

    async def leggi() -> Any:
        return type("L", (), {"segnalazioni": [], "corrections": ()})()

    monkeypatch.setattr(cmd.params_repo, "active", get_active)
    monkeypatch.setattr(cmd.params_repo, "by_id", by_id)
    monkeypatch.setattr(cmd.params_repo, "rollback", rollback)
    monkeypatch.setattr(cmd.comune_alerts_repo, "version_states", version_states)
    monkeypatch.setattr(cmd.comune_alerts_repo, "day_series", day_series)
    monkeypatch.setattr(cmd.comune_alerts_repo, "rome_today", lambda: TODAY)
    monkeypatch.setattr(cmd.catalogo_verita_repo, "leggi", leggi)
    monkeypatch.setattr(cmd, "build_catalogue", lambda *_a, **_k: [])
    monkeypatch.setattr(cmd, "eventi_veri", lambda *_a: events)
    return calls


async def _check() -> tuple[list[str], dict[str, Any]]:
    from limen.core.models.hazard import HazardType
    from limen.core.truth_quality import TruthFilters

    return await cmd.check_active(HazardType.LANDSLIDE, truth_filters=TruthFilters())


async def test_load_over_cap_rolls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    series, events = _scenario(40, 12)
    calls = _patch(
        monkeypatch,
        active=_version(7, EVERYTHING, previous_id=3),
        previous=replace(_version(3, PREVIOUS), status="retired"),
        states=_states(series, EVERYTHING),
        series=series,
        events=events,
    )
    reasons, info = await _check()
    assert any("carico" in r for r in reasons)
    [call] = calls.rollbacks
    assert call["actor"] == "lab:active-health"
    assert call["expected_active_id"] == 7
    assert call["reasons"] == reasons
    assert info["restored"] == 3


async def test_recall_drop_over_margin_rolls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    series, events = _scenario(40, 12)
    calls = _patch(
        monkeypatch,
        active=_version(7, MISSES_PRECURSOR, previous_id=3),
        previous=replace(_version(3, SEES_PRECURSOR), status="retired"),
        states=_states(series, MISSES_PRECURSOR),
        series=series,
        events=events,
    )
    reasons, info = await _check()
    assert len(reasons) == 1 and "recall" in reasons[0]
    assert info["health"]["lead_recall"] == 0.0
    assert info["health"]["previous_lead_recall"] == 1.0
    assert len(calls.rollbacks) == 1


async def test_recall_within_margin_keeps_the_version(monkeypatch: pytest.MonkeyPatch) -> None:
    series, events = _scenario(40, 12)
    calls = _patch(
        monkeypatch,
        active=_version(7, SEES_PRECURSOR, previous_id=3),
        previous=replace(_version(3, MISSES_PRECURSOR), status="retired"),
        states=_states(series, SEES_PRECURSOR),
        series=series,
        events=events,
    )
    reasons, _ = await _check()
    assert reasons == [] and calls.rollbacks == []


async def test_overload_shared_with_the_previous_rule_does_not_roll_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    series, events = _scenario(40, 12)
    calls = _patch(
        monkeypatch,
        active=_version(7, EVERYTHING, previous_id=3),
        previous=replace(_version(3, EVERYTHING), status="retired"),
        states=_states(series, EVERYTHING),
        series=series,
        events=events,
    )
    reasons, info = await _check()
    assert info["health"]["load"] == info["health"]["previous_load"] == 1.0
    assert reasons == [] and calls.rollbacks == []


async def test_before_min_days_the_version_is_under_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    series, events = _scenario(40, 12)
    early = {
        c: {d: a for d, a in pg.items() if d < DAY0 + timedelta(days=3)}
        for c, pg in _states(series, EVERYTHING).items()
    }
    calls = _patch(
        monkeypatch,
        active=_version(7, EVERYTHING, previous_id=3),
        previous=replace(_version(3, PREVIOUS), status="retired"),
        states=early,
        series=series,
        events=events,
    )
    reasons, info = await _check()
    assert info["health"]["days"] == 3 and "osservazione" in info["note"]
    assert reasons == [] and calls.rollbacks == []


async def test_few_episodes_only_load_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    series, events = _scenario(40, 2)
    calls = _patch(
        monkeypatch,
        active=_version(7, MISSES_PRECURSOR),
        states=_states(series, MISSES_PRECURSOR),
        series=series,
        events=events,
    )
    reasons, info = await _check()
    # Recall crollata ma su due episodi: rumore, e il carico è nei limiti.
    assert info["health"]["episodes"] == 2
    assert reasons == [] and calls.rollbacks == []


async def test_few_episodes_load_still_rolls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    series, events = _scenario(40, 2)
    calls = _patch(
        monkeypatch,
        active=_version(7, EVERYTHING),
        states=_states(series, EVERYTHING),
        series=series,
        events=events,
    )
    reasons, _ = await _check()
    assert len(reasons) == 1 and "carico" in reasons[0]
    assert len(calls.rollbacks) == 1


def test_days_missing_from_the_states_are_not_measured() -> None:
    """Un giorno senza stato (di un'altra versione, a monte) non è né calmo né in allerta.

    Il filtro SQL per versione lo copre l'integrazione (``version_states``)."""
    series, events = _scenario(40, 12)
    full = _states(series, EVERYTHING)
    half = {
        c: {d: a for d, a in pg.items() if d < DAY0 + timedelta(days=5)} for c, pg in full.items()
    }
    whole = ps.active_health(full, series, PREVIOUS, events, DAY0)
    part = ps.active_health(half, series, PREVIOUS, events, DAY0)
    assert whole.load == pytest.approx(1.0) and part.load == pytest.approx(1.0)
    # Gli eventi dei giorni non scritti dalla versione non si contano.
    assert part.events < whole.events
    assert ps.active_health({}, series, PREVIOUS, events, DAY0).load is None


async def test_unmeasured_active_days_are_not_calm(monkeypatch: pytest.MonkeyPatch) -> None:
    series, events = _scenario(40, 12)
    states = {c: dict.fromkeys(pg) for c, pg in _states(series, EVERYTHING).items()}
    calls = _patch(
        monkeypatch, active=_version(7, EVERYTHING), states=states, series=series, events=events
    )
    reasons, info = await _check()
    assert info["health"]["load"] is None and reasons == [] and calls.rollbacks == []


async def test_no_active_version_is_a_noop(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from contextlib import asynccontextmanager

    calls = _patch(monkeypatch, active=None, states={}, series={}, events=[])

    @asynccontextmanager
    async def pool() -> Any:
        yield None

    monkeypatch.setenv("LIMEN_ACTIVE_HEALTH_HAZARD", "")
    monkeypatch.setenv("LIMEN_TRUTH_INDEPENDENT_ONLY", "")
    monkeypatch.setenv("LIMEN_TRUTH_MIN_QUALITY", "")
    monkeypatch.setattr(cmd, "lifespan_pool", pool)
    monkeypatch.setattr(cmd, "REPORTS_DIR", tmp_path)
    assert await cmd.run() == 0
    assert calls.rollbacks == []
    # Il laboratorio conta come fallita una corsa senza report.
    assert "Nessuna versione attiva" in next(tmp_path.glob("*.md")).read_text()


async def test_activated_today_has_no_concluded_day(monkeypatch: pytest.MonkeyPatch) -> None:
    series, events = _scenario(40, 12)
    calls = _patch(
        monkeypatch,
        active=replace(
            _version(7, EVERYTHING), activated_at=datetime.combine(TODAY, time(8), tzinfo=ROME)
        ),
        states={},
        series=series,
        events=events,
    )
    reasons, info = await _check()
    assert reasons == [] and "health" not in info and calls.rollbacks == []


async def test_a_new_activation_in_between_leaves_it_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    series, events = _scenario(40, 12)
    _patch(
        monkeypatch,
        active=_version(7, EVERYTHING),
        states=_states(series, EVERYTHING),
        series=series,
        events=events,
        cas_fails=True,
    )
    reasons, info = await _check()
    assert reasons == [] and "restored" not in info


async def test_run_writes_report_and_rolls_back_regardless_of_apply(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from contextlib import asynccontextmanager

    series, events = _scenario(40, 12)
    calls = _patch(
        monkeypatch,
        active=_version(7, EVERYTHING, previous_id=3),
        previous=replace(_version(3, PREVIOUS), status="retired"),
        states=_states(series, EVERYTHING),
        series=series,
        events=events,
    )

    @asynccontextmanager
    async def pool() -> Any:
        yield None

    monkeypatch.setenv("LAB__APPLY", "false")
    monkeypatch.setenv("LIMEN_ACTIVE_HEALTH_HAZARD", "")
    monkeypatch.setenv("LIMEN_TRUTH_INDEPENDENT_ONLY", "")
    monkeypatch.setenv("LIMEN_TRUTH_MIN_QUALITY", "")
    monkeypatch.setattr(cmd, "lifespan_pool", pool)
    monkeypatch.setattr(cmd, "REPORTS_DIR", tmp_path)
    assert await cmd.run() == 0
    assert len(calls.rollbacks) == 1
    text = next(tmp_path.glob("*.md")).read_text()
    assert "Rollback eseguito" in text


async def test_report_does_not_claim_a_rollback_that_did_not_happen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    series, events = _scenario(40, 12)
    _patch(
        monkeypatch,
        active=_version(7, EVERYTHING),
        states=_states(series, EVERYTHING),
        series=series,
        events=events,
        cas_fails=True,
    )
    _, info = await _check()
    assert "Rollback eseguito" not in cmd.report_body(HazardType.LANDSLIDE, info)
