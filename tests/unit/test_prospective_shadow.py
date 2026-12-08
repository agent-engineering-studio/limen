"""La misura prospettica in ombra (#876): la proposta contro il riferimento, dopo la proposta."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from limen.cli import lab_params
from limen.core import benchmark as bm
from limen.core import parameter_promotion as pp
from limen.core import prospective_shadow as ps
from limen.core.alert_rule_search import apply_rule, normalize
from limen.core.comune_alerts import AlertRuleParams, comune_alert_states
from limen.data.repos import esperimenti_repo as repo

ROME = ZoneInfo("Europe/Rome")
DAY0 = date(2026, 12, 1)
SINCE = datetime.combine(DAY0, time.min, tzinfo=ROME)
PROPOSED_AT = SINCE - timedelta(hours=10)

REFERENCE = AlertRuleParams(aggregation="day", window_days=1, decay=0.5, cutoff=0.5)
# 0,4 e non più bassa: il cutoff di una frana non scende sotto Moderato (0,35).
BETTER = AlertRuleParams(aggregation="day", window_days=1, decay=0.5, cutoff=0.4)


CALM = 1000
NOISE = 450
N_CD = (40 + CALM) * 10


def _scenario(
    n_events: int = 40, calm: int = CALM, days: int = 10, noise: int = NOISE
) -> tuple[Any, list[Any]]:
    """Ogni comune con un evento ha 0,4 il giorno prima: la soglia 0,4 lo vede, la 0,5 no.

    ``noise`` comuni calmi hanno un giorno a 0,6 senza evento: entrambe le
    regole lo accendono, così il carico del riferimento non è zero."""
    series: dict[str, dict[date, float | None]] = {}
    events: list[bm.EventoVero] = []
    span = [DAY0 + timedelta(days=k) for k in range(-6, days)]
    for i in range(n_events):
        c = f"E{i:03d}"
        d = DAY0 + timedelta(days=2 + i % (days - 2))
        series[c] = {g: (0.4 if g == d - timedelta(days=1) else 0.1) for g in span}
        events.append(bm.EventoVero(c, d, f"ep{i % 12}", "Liguria", "inverno"))
    for i in range(calm):
        loud = DAY0 + timedelta(days=i % days) if i < noise else None
        series[f"C{i:03d}"] = {g: (0.6 if g == loud else 0.1) for g in span}
    return series, events


def _proposal(gate: str | None = "GO") -> pp.Proposal:
    return pp.Proposal(
        hazard="landslide",
        kind="alert_rule",
        params=BETTER.model_dump(),
        gate_outcome=gate,
        proposed_at=PROPOSED_AT,
    )


def test_evidence_same_days_for_both_rules() -> None:
    series, events = _scenario()
    # Un comune-giorno non misurato resta fuori da entrambe, mai come zero.
    series["C999"][DAY0 + timedelta(days=3)] = None
    proposed, reference, days = ps.shadow_readings(
        series, BETTER, REFERENCE, events, SINCE, bm.protocollo()
    )
    assert days[0] == DAY0 and all(g >= DAY0 for g in days)
    assert proposed.comuni_giorno == reference.comuni_giorno == N_CD - 1
    assert [e.evento for e in proposed.esiti] == [e.evento for e in reference.esiti]
    ev = ps.evidence_for(series, BETTER, REFERENCE, events, SINCE)
    assert ev.measured_from == SINCE
    assert ev.lead_recall == 1.0 and ev.reference_lead_recall == 0.0
    assert ev.load == pytest.approx((40 + NOISE) / (N_CD - 1))
    assert ev.reference_load == pytest.approx(NOISE / (N_CD - 1))
    assert (ev.events, ev.episodes) == (40, 12)


def test_days_before_since_are_not_measured() -> None:
    series, events = _scenario()
    early = bm.EventoVero("E000", DAY0 - timedelta(days=1), "ep-early", "Liguria", "inverno")
    ev = ps.evidence_for(series, BETTER, REFERENCE, [*events, early], SINCE)
    assert ev.events == 40


def test_episode_straddling_since_is_excluded_whole() -> None:
    """Come ``escluso`` nel benchmark: metà episodio prima della proposta non conta."""
    series, events = _scenario()
    early = bm.EventoVero("E000", DAY0 - timedelta(days=1), "ep0", "Liguria", "inverno")
    ev = ps.evidence_for(series, BETTER, REFERENCE, [*events, early], SINCE)
    # ep0 ha quattro eventi dopo SINCE (i = 0, 12, 24, 36): escono tutti.
    assert (ev.events, ev.episodes) == (36, 11)


@pytest.mark.parametrize(
    "rule",
    [
        AlertRuleParams(aggregation="day", window_days=3, decay=0.5, cutoff=0.3),
        AlertRuleParams(aggregation="max", window_days=3, decay=0.5, cutoff=0.3),
        AlertRuleParams(aggregation="mean", window_days=4, decay=0.5, cutoff=0.3),
    ],
)
def test_whole_series_transform_equals_production_per_day(rule: AlertRuleParams) -> None:
    """Fuori da ewma, la serie intera dà quello che la produzione calcola giorno per giorno."""
    series, _ = _scenario(n_events=6, calm=4, noise=2)
    series["C000"][DAY0 + timedelta(days=4)] = None
    del series["C001"][DAY0 + timedelta(days=5)]
    transformed = ps.production_transform(series, rule)
    for c, pg in series.items():
        for d in pg:
            history = {
                g: pg[g] for k in range(rule.window_days + 1) if (g := d - timedelta(days=k)) in pg
            }
            expected = apply_rule({c: history}, normalize(rule.model_dump(exclude={"cutoff"})))
            assert transformed[c][d] == expected[c][d]


def test_shadow_alerts_are_the_production_states() -> None:
    """Lo stato d'allerta in ombra è quello che limen-core scriverebbe per comune."""
    series, _ = _scenario(n_events=5, calm=3, noise=1)
    rule = AlertRuleParams(aggregation="ewma", window_days=2, decay=0.4, cutoff=0.2)
    transformed = ps.production_transform(series, rule)
    for d in [DAY0 + timedelta(days=k) for k in range(10)]:
        history = {
            c: {g: v for g, v in pg.items() if d - timedelta(days=rule.window_days) <= g <= d}
            for c, pg in series.items()
        }
        states = comune_alert_states(history, rule, d)
        for c, pg in transformed.items():
            v = pg[d]
            assert states[c] == (None if v is None else v >= rule.cutoff)


def test_no_events_gives_none_recall_hold() -> None:
    series, _ = _scenario()
    ev = ps.evidence_for(series, BETTER, REFERENCE, [], SINCE)
    assert ev.lead_recall is None and ev.reference_lead_recall is None
    assert ev.events == 0 and ev.load == pytest.approx((40 + NOISE) / N_CD)
    decision = pp.decide(
        _proposal(),
        active_params=None,
        last_change_at=None,
        evidence=ev,
        apply_switch=True,
        now=SINCE + timedelta(days=11),
        p=pp.policy(),
    )
    assert decision.action == "hold"
    assert decision.checks["prospective"] is None


def test_better_rule_activates_with_switch() -> None:
    series, events = _scenario()
    ev = ps.evidence_for(series, BETTER, REFERENCE, events, SINCE)
    kwargs: dict[str, Any] = {
        "active_params": None,
        "last_change_at": None,
        "evidence": ev,
        "now": SINCE + timedelta(days=11),
        "p": pp.policy(),
    }
    on = pp.decide(_proposal("GO"), apply_switch=True, **kwargs)
    assert on.action == "activate" and not on.dry_run
    assert pp.decide(_proposal("GO"), apply_switch=False, **kwargs).dry_run
    # La regola peggiore del riferimento non passa: rifiuto.
    worse = ps.evidence_for(series, REFERENCE, BETTER, events, SINCE)
    assert pp.decide(
        _proposal("GO"), apply_switch=True, **{**kwargs, "evidence": worse}
    ).action == ("reject")


def test_more_recall_with_too_much_load_holds() -> None:
    """R16: 40 allerte in più su 200 del riferimento sono +20 %, oltre la tolleranza."""
    series, events = _scenario(noise=200)
    ev = ps.evidence_for(series, BETTER, REFERENCE, events, SINCE)
    assert ev.lead_recall == 1.0 and ev.load is not None and ev.reference_load is not None
    assert ev.load > ev.reference_load * (1 + pp.policy().prospective.load_tolerance)
    d = pp.decide(
        _proposal("GO"),
        active_params=None,
        last_change_at=None,
        evidence=ev,
        apply_switch=True,
        now=SINCE + timedelta(days=11),
        p=pp.policy(),
    )
    assert d.action == "hold" and d.checks["prospective"] is None


def test_proposal_params_take_the_base_cutoff() -> None:
    """Una proposta senza cutoff si misura con quello che la produzione userebbe."""
    params = ps.rule_params({"aggregation": "max", "window_days": 2, "decay": 0.5}, REFERENCE)
    assert params.cutoff == REFERENCE.cutoff and params.aggregation == "max"


def test_since_is_the_day_after_the_proposal_inside_the_sealed_period() -> None:
    proposed_at = datetime(2026, 12, 3, 22, 30, tzinfo=UTC)  # già il 3 sera, il 3 in Italia
    assert ps.measurement_start(proposed_at, date(2026, 11, 1)) == datetime.combine(
        date(2026, 12, 4), time.min, tzinfo=ROME
    )
    assert ps.measurement_start(proposed_at, date(2026, 12, 20)) == datetime.combine(
        date(2026, 12, 20), time.min, tzinfo=ROME
    )


# ----- consider_experiment: l'ultima evidenza arriva a decide -------------------


def _esperimento(comando: str, metriche: dict[str, Any]) -> Any:
    return repo.Esperimento(
        id=7,
        nome="t",
        descrizione="",
        hazard_type="landslide",
        comando=comando,
        parametri={},
        argomenti=[],
        issue=None,
        stato="finito",
        priorita=0,
        creato_at=datetime.now(UTC),
        iniziato_at=None,
        finito_at=None,
        avanzamento=None,
        metriche=metriche,
        provenienza=None,
        errore=None,
        decisione=None,
        decisione_nota=None,
        decisione_at=None,
    )


def _version(vid: int, status: str = "proposed") -> Any:
    from limen.data.repos.lab_parameters_repo import ParameterVersion

    return ParameterVersion(
        id=vid,
        hazard="landslide",
        kind="alert_rule",
        params=BETTER.model_dump(),
        params_sha256="x",
        status=status,
        source_experiment_id=1,
        gate={"outcome": "GO"},
        previous_id=None,
        created_at=PROPOSED_AT,
        activated_at=None,
        ended_at=None,
    )


async def test_prospective_run_decides_open_proposals_with_latest_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ev = pp.ProspectiveEvidence(40, 12, 1.0, 0.0, 0.01, 0.01, SINCE)
    seen: list[tuple[int, Any, bool]] = []

    async def dettaglio(_id: int) -> Any:
        return _esperimento("prospective-shadow", {"hazard": "landslide", "versions": [3, 4]})

    async def proposed(hazard: str, kind: str) -> list[Any]:
        assert (hazard, kind) == ("landslide", "alert_rule")
        return [_version(3), _version(4)]

    async def latest(version_id: int, reference_id: int | None) -> Any:
        assert reference_id is None
        return ev if version_id == 3 else None

    async def active(_h: str, _k: str) -> Any:
        return None

    async def decide_and_apply(
        version: Any, *, apply_switch: bool, actor: str, evidence: Any
    ) -> Any:
        seen.append((version.id, evidence, apply_switch))
        return pp.Decision("hold", (), not apply_switch)

    monkeypatch.setattr(lab_params.repo, "dettaglio", dettaglio)
    monkeypatch.setattr(lab_params.params_repo, "proposed", proposed)
    monkeypatch.setattr(lab_params.params_repo, "active", active)
    monkeypatch.setattr(lab_params.evidence_repo, "latest", latest)
    monkeypatch.setattr(lab_params, "_decide_and_apply", decide_and_apply)
    await lab_params.consider_experiment(7, apply_switch=True)
    assert seen == [(3, ev, True), (4, None, True)]


# ----- il comando: legge in sola lettura, scrive solo l'evidenza ----------------


def _patch_command(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
    *,
    holdouts: list[Any],
    series: Any,
    events: list[Any],
) -> tuple[list[Any], list[tuple[Any, date, date]]]:
    from contextlib import asynccontextmanager

    from limen.cli import prospective_shadow as cmd
    from limen.data.repos.lab_holdout_repo import Holdout

    written: list[Any] = []
    reads: list[tuple[Any, date, date]] = []

    @asynccontextmanager
    async def pool() -> Any:
        yield None

    async def open_holdouts() -> list[Holdout]:
        return holdouts

    async def proposed(_h: str, _k: str) -> list[Any]:
        return [_version(3)]

    async def active_rule(_h: Any) -> tuple[AlertRuleParams, int | None]:
        return REFERENCE, None

    async def leggi() -> Any:
        return type("L", (), {"segnalazioni": [], "corrections": ()})()

    async def day_series(hazard: Any, start: date, end: date) -> Any:
        reads.append((hazard, start, end))
        return series

    async def insert(version_id: int, hazard: str, ev: Any, **kw: Any) -> int:
        written.append((version_id, hazard, ev, kw))
        return 1

    monkeypatch.setenv("LIMEN_PROSPECTIVE_HAZARD", "")
    monkeypatch.setenv("LIMEN_TRUTH_INDEPENDENT_ONLY", "")
    monkeypatch.setenv("LIMEN_TRUTH_MIN_QUALITY", "")
    monkeypatch.setattr(cmd, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(cmd, "lifespan_pool", pool)
    monkeypatch.setattr(cmd.lab_holdout_repo, "open_holdouts", open_holdouts)
    monkeypatch.setattr(cmd.params_repo, "proposed", proposed)
    monkeypatch.setattr(cmd, "active_rule", active_rule)
    monkeypatch.setattr(cmd.catalogo_verita_repo, "leggi", leggi)
    monkeypatch.setattr(cmd, "build_catalogue", lambda *_a, **_k: [])
    monkeypatch.setattr(cmd, "eventi_veri", lambda *_a: events)
    monkeypatch.setattr(cmd.comune_alerts_repo, "day_series", day_series)
    monkeypatch.setattr(cmd.comune_alerts_repo, "rome_today", lambda: DAY0 + timedelta(days=10))
    monkeypatch.setattr(cmd.evidence_repo, "insert", insert)
    return written, reads


async def test_command_writes_evidence_from_the_day_after_the_proposal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    import json

    from limen.cli import prospective_shadow as cmd
    from limen.data.repos.lab_holdout_repo import Holdout

    series, events = _scenario()
    sealed = Holdout(1, "landslide", date(2026, 11, 1), None, 1, 0)
    written, reads = _patch_command(
        monkeypatch, tmp_path, holdouts=[sealed], series=series, events=events
    )
    assert await cmd.run() == 0
    [(vid, hazard, ev, kw)] = written
    assert (vid, hazard, kw["reference_version_id"]) == (3, "landslide", None)
    assert ev.measured_from == SINCE and ev.lead_recall == 1.0
    assert kw["measured_to"] == datetime.combine(DAY0 + timedelta(days=10), time.min, tzinfo=ROME)
    # Storia: finestra d'anticipo (3) più la finestra più lunga delle due regole (1).
    assert reads[0][1:] == (DAY0 - timedelta(days=4), DAY0 + timedelta(days=10))
    metrics = json.loads(next(tmp_path.glob("*.metriche.json")).read_text())
    assert metrics["versions"] == [3]


async def test_command_without_sealed_period_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from limen.cli import prospective_shadow as cmd

    written, reads = _patch_command(monkeypatch, tmp_path, holdouts=[], series={}, events=[])
    assert await cmd.run() == 0
    assert written == [] and reads == []
    assert list(tmp_path.glob("*.md"))


async def test_a_bad_proposal_is_a_note_not_a_failed_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    import json

    from limen.cli import prospective_shadow as cmd
    from limen.data.repos.lab_holdout_repo import Holdout

    series, events = _scenario()
    sealed = Holdout(1, "landslide", date(2026, 11, 1), None, 1, 0)
    written, _ = _patch_command(
        monkeypatch, tmp_path, holdouts=[sealed], series=series, events=events
    )

    async def proposed(_h: str, _k: str) -> list[Any]:
        from dataclasses import replace

        return [replace(_version(2), params={"aggregation": "median"}), _version(3)]

    monkeypatch.setattr(cmd.params_repo, "proposed", proposed)
    assert await cmd.run() == 0
    assert [w[0] for w in written] == [3]
    metrics = json.loads(next(tmp_path.glob("*.metriche.json")).read_text())
    assert metrics["versions"] == [3]
    assert any("Versione 2" in n for n in metrics["notes"])
