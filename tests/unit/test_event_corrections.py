"""Le correzioni del catalogo della verità come strato sopra le fonti (#884). Puro."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest

from limen.core import catalogo_verita as cv
from limen.core.event_corrections import (
    Correction,
    CorrectionRejectedError,
    CorrectionReport,
    CorrectionValue,
    PlannedCorrection,
    as_field,
    corrected_events,
    corrections_digest,
    effective,
    event_id,
    parse_value,
    plan_correction,
)
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import (
    CalibrationUse,
    TruthFilters,
    build_catalogue,
    build_catalogue_report,
    independence_audit,
    truth_quality,
)

CFG = cv.configurazione()
NOW = datetime(2026, 12, 8, tzinfo=UTC)
L = HazardType.LANDSLIDE
#: NR tarata sulle frane sempre e ovunque: con il filtro d'indipendenza sparisce.
TQ = truth_quality().model_copy(
    update={
        "calibration_use": {
            "NR": (CalibrationUse(hazard=L, yaml="x.yaml", keys=("k",), reference="prova"),)
        }
    }
)
ONLY = TruthFilters(independent_only=True)


def _d(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, tzinfo=UTC)


def _s(
    chiave: str,
    quando: datetime,
    istat: str = "010025",
    fonte: str = "NR",
    *,
    p_ora: str = "T3",
    hazard: HazardType = L,
) -> cv.Segnalazione:
    return cv.Segnalazione(
        hazard=hazard,
        fonte=fonte,
        chiave=chiave,
        quando=quando,
        istat=istat,
        regione="it-liguria",
        precisione_ora=p_ora,
        precisione_luogo="P10",
    )


#: Frane in Liguria: A (NR, con un doppione di franeitalia meno preciso, A2), B un
#: giorno dopo (stesso episodio), C un mese dopo.
REPORTS = [
    _s("a", _d(2021, 10, 4), "010025", p_ora="T1"),
    _s("a2", _d(2021, 10, 4, 18), "010025", fonte="franeitalia"),
    _s("b", _d(2021, 10, 5), "010030", fonte="franeitalia"),
    _s("c", _d(2021, 11, 20), "010040"),
]
A, A2, B, C = "NR:a", "franeitalia:a2", "franeitalia:b", "NR:c"

_ids = iter(range(1, 10_000))


def _c(ident: str, field: str, value: CorrectionValue, region: str | None = None) -> Correction:
    return Correction(
        hazard=L,
        event_id=ident,
        field=as_field(field),
        value=value,
        region=region,
        id=next(_ids),
    )


def _by_id(events: list[cv.Evento]) -> dict[str, cv.Evento]:
    return {event_id(e): e for e in events}


def test_no_corrections_is_the_same_catalogue_and_fingerprint() -> None:
    plain = cv.episodi(cv.deduplica(REPORTS, CFG), CFG)
    assert build_catalogue(REPORTS, CFG, corrections=()) == plain
    for filters in (TruthFilters(min_quality=0), ONLY):
        old_style = build_catalogue(REPORTS, CFG, filters, TQ)
        assert build_catalogue(REPORTS, CFG, filters, TQ, corrections=()) == old_style
    assert build_catalogue_report(REPORTS, CFG).summary() is None


def test_occurred_at_and_istat_code_replace_time_and_comune() -> None:
    corr = [
        _c(C, "occurred_at", _d(2021, 10, 6)),
        _c(A, "istat_code", "099001", region="it-emilia-romagna"),
    ]
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=corr))
    assert out[C].quando == _d(2021, 10, 6)
    assert out[C].episodio == out[B].episodio
    assert (out[A].istat, out[A].regione) == ("099001", "it-emilia-romagna")
    assert out[A].episodio != out[B].episodio


def test_a_correction_on_any_member_of_the_group_applies() -> None:
    corrected = build_catalogue_report(
        REPORTS, CFG, corrections=[_c(A2, "occurred_at", _d(2021, 10, 3))]
    )
    assert _by_id(corrected.events)[A].quando == _d(2021, 10, 3)
    assert len(corrected.corrections.applied) == 1


def test_latest_correction_wins_and_a_revert_restores_the_fingerprint() -> None:
    base = cv.impronta(build_catalogue(REPORTS, CFG), CFG)
    moved = [_c(A, "occurred_at", _d(2021, 9, 1))]
    assert cv.impronta(build_catalogue(REPORTS, CFG, corrections=moved), CFG) != base
    reverted = [*moved, _c(A2, "occurred_at", _d(2021, 10, 4))]
    assert cv.impronta(build_catalogue(REPORTS, CFG, corrections=reverted), CFG) == base


def test_duplicate_of_merges_into_the_target() -> None:
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=[_c(C, "duplicate_of", A)]))
    assert C not in out
    assert out[A].fonti == ("NR", "franeitalia") and out[A].segnalazioni == 3
    # Anche quando la destinazione è indicata con un altro membro del suo gruppo.
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=[_c(B, "duplicate_of", A2)]))
    assert B not in out and out[A].segnalazioni == 3


def test_duplicate_chain_follows_and_null_separates() -> None:
    corr = [_c(C, "duplicate_of", B), _c(B, "duplicate_of", A)]
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=corr))
    assert set(out) == {A} and out[A].segnalazioni == 4
    back = [_c(C, "duplicate_of", A), _c(C, "duplicate_of", None)]
    assert C in _by_id(build_catalogue(REPORTS, CFG, corrections=back))


def test_a_duplicate_whose_target_is_missing_keeps_the_event() -> None:
    corr = _c(C, "duplicate_of", "NR:non-ce")
    events, report = corrected_events(REPORTS, REPORTS, CFG, [corr])
    assert C in _by_id(events)
    assert report.orphaned == (corr.id,) and report.applied == ()


def test_a_duplicate_cycle_keeps_both_events() -> None:
    one, two = _c(B, "duplicate_of", C), _c(C, "duplicate_of", B)
    events, report = corrected_events(REPORTS, REPORTS, CFG, [one, two])
    assert {B, C} <= set(_by_id(events))
    assert set(report.orphaned) == {one.id, two.id}


def test_corrections_on_unknown_events_are_orphaned_not_silent() -> None:
    plain = build_catalogue(REPORTS, CFG)
    corr = [_c("NR:zzz", "occurred_at", _d(2020, 1, 1)), _c("NR:zzz", "independent", True)]
    corrected = build_catalogue_report(REPORTS, CFG, corrections=corr)
    assert corrected.events == plain
    assert set(corrected.corrections.orphaned) == {c.id for c in corr if c.id is not None}
    summary = corrected.summary([99])
    assert summary is not None and summary["corrections_invalid"] == [99]


def test_a_comune_gone_from_comuni_orphans_the_correction() -> None:
    corr = _c(A, "istat_code", "099001", region=None)
    corrected = build_catalogue_report(REPORTS, CFG, corrections=[corr])
    assert _by_id(corrected.events)[A].istat == "010025"
    assert corrected.corrections.orphaned == (corr.id,)


# --- independent: la fonte e il filtro d'indipendenza ------------------------


def test_independent_true_keeps_every_report_of_a_tainted_event() -> None:
    plain = _by_id(build_catalogue(REPORTS, CFG, ONLY, TQ))
    # Senza correzioni A resta, ma da A2 (franeitalia); C (solo NR) sparisce.
    assert C not in plain and A2 in plain
    corr = [_c(C, "independent", True), _c(A, "independent", True)]
    out = _by_id(build_catalogue(REPORTS, CFG, ONLY, TQ, corrections=corr))
    assert C in out
    # Vero vale per tutto il gruppo: torna anche la segnalazione NR di A, la più precisa.
    assert A in out and out[A].segnalazioni == 2


def test_independent_false_drops_a_clean_event_and_off_changes_nothing() -> None:
    corr = [_c(B, "independent", False)]
    assert B not in _by_id(build_catalogue(REPORTS, CFG, ONLY, TQ, corrections=corr))
    assert build_catalogue(REPORTS, CFG, corrections=corr) == build_catalogue(REPORTS, CFG)


def test_a_correction_on_a_filtered_event_is_filtered_not_orphaned() -> None:
    corr = _c(C, "occurred_at", _d(2021, 11, 21))
    report = build_catalogue_report(REPORTS, CFG, ONLY, TQ, corrections=[corr]).corrections
    assert report.filtered == (corr.id,) and report.orphaned == ()


def test_independence_audit_honours_the_override() -> None:
    def _indep(corr: list[Correction]) -> int:
        audit = independence_audit(REPORTS, CFG, TQ, corrections=corr)
        return sum(p.independent_events for p in audit.periods)

    base = _indep([])
    assert _indep([_c(C, "independent", True)]) == base + 1
    assert _indep([_c(B, "independent", False)]) == base - 1


def test_digest_follows_the_corrections_in_force() -> None:
    one = [_c(B, "independent", False)]
    assert corrections_digest(one) != corrections_digest([])
    assert corrections_digest([*one, _c(B, "independent", True)]) != corrections_digest(one)


# --- validazione -----------------------------------------------------------


def _plan(
    ident: str,
    field: str,
    value: Any,
    *,
    prior: list[Correction] | None = None,
    region: str | None = None,
    actor: str = "cli:prova",
    reports: list[cv.Segnalazione] | None = None,
    hazard: HazardType | None = None,
    sealed: dict[str, date] | None = None,
) -> PlannedCorrection:
    return plan_correction(
        reports or REPORTS,
        CFG,
        TQ,
        prior or [],
        ident,
        field,
        value,
        actor=actor,
        region=region,
        now=NOW,
        hazard=hazard,
        sealed=sealed,
    )


def test_plan_takes_the_old_value_from_the_corrected_view() -> None:
    p = _plan(A2, "occurred_at", "2021-10-03T08:00+00:00")
    # L'id del registro è quello dell'evento, anche se si è indicato un altro membro.
    assert p.correction.event_id == A
    assert p.old_value == _d(2021, 10, 4) and p.new_value == _d(2021, 10, 3, 8)
    p = _plan(A, "occurred_at", "2021-10-04T12:00Z", prior=[_c(A, "occurred_at", p.new_value)])
    assert p.old_value == _d(2021, 10, 3, 8)


def test_plan_independent_starts_from_the_computed_independence() -> None:
    # C è solo NR, tarata: indipendente vale falso, e vero è un cambiamento.
    p = _plan(C, "independent", "true")
    assert (p.old_value, p.new_value) == (False, True)
    with pytest.raises(CorrectionRejectedError, match="niente da cambiare"):
        _plan(B, "independent", True)


@pytest.mark.parametrize(
    ("ident", "field", "value", "region", "match"),
    [
        (A, "comune", "x", None, "campo non correggibile"),
        ("NR:zzz", "independent", True, None, "non nel catalogo"),
        (A, "duplicate_of", A, None, "sé stesso"),
        (A, "duplicate_of", A2, None, "sé stesso"),
        (A, "duplicate_of", "NR:zzz", None, "non nel catalogo"),
        (A, "istat_code", "999999", None, "comune non noto"),
        (A, "istat_code", "010030", "it-liguria", "fuori dall'evento"),
        (A, "occurred_at", "2021-10-04", None, "fuso"),
        (A, "occurred_at", "1850-01-01T00:00Z", None, "plausibile"),
        (A, "occurred_at", "2027-06-01T00:00Z", None, "plausibile"),
        (A, "occurred_at", "ieri", None, "non leggibile"),
        (A, "independent", "forse", None, "vero o falso"),
        (A, "istat_code", "010025", "it-liguria", "niente da cambiare"),
    ],
)
def test_plan_rejects(ident: str, field: str, value: Any, region: str | None, match: str) -> None:
    with pytest.raises(CorrectionRejectedError, match=match):
        _plan(ident, field, value, region=region)


def test_plan_moves_a_cronaca_event_only_among_the_comuni_of_its_verification() -> None:
    f = HazardType.FLOOD
    reports = [
        _s("v1:010025", _d(2024, 10, 1), "010025", fonte="cronaca", hazard=f),
        _s("v1:010030", _d(2024, 10, 1), "010030", fonte="cronaca", hazard=f),
        _s("v2:010040", _d(2024, 10, 1), "010040", fonte="cronaca", hazard=f),
    ]
    p = _plan("cronaca:v1:010025", "istat_code", "010030", region="x", reports=reports)
    assert p.new_value == "010030"
    with pytest.raises(CorrectionRejectedError, match="fuori dall'evento"):
        _plan("cronaca:v1:010025", "istat_code", "010040", region="x", reports=reports)


def test_plan_rejects_a_cycle_and_a_broken_chain_with_their_own_message() -> None:
    with pytest.raises(CorrectionRejectedError, match="tondo"):
        _plan(A, "duplicate_of", B, prior=[_c(B, "duplicate_of", A)])
    with pytest.raises(CorrectionRejectedError, match="non c'è"):
        _plan(A, "duplicate_of", B, prior=[_c(B, "duplicate_of", "NR:sparita")])


def test_a_duplicate_can_be_separated_again() -> None:
    p = _plan(B, "duplicate_of", "", prior=[_c(B, "duplicate_of", A)])
    assert (p.old_value, p.new_value) == (A, None)


def test_the_ai_shifts_a_date_only_within_the_configured_cap() -> None:
    assert CFG.ai_max_shift_hours == 72
    _plan(A, "occurred_at", "2021-10-06T12:00Z", actor="ai:raccolta")
    with pytest.raises(CorrectionRejectedError, match="serve una persona"):
        _plan(A, "occurred_at", "2021-10-09T12:00Z", actor="ai:raccolta")
    _plan(A, "occurred_at", "2021-10-09T12:00Z", actor="cli:gz")
    # Fuori dall'impronta: il manifest e l'impronta del catalogo non la vedono.
    assert "ai_max_shift_hours" not in CFG.model_dump(mode="json")


def test_the_ai_does_not_cross_a_sealed_boundary_but_a_human_may() -> None:
    sealed = {"landslide": date(2021, 10, 5)}
    with pytest.raises(CorrectionRejectedError, match="periodo sigillato"):
        _plan(A, "occurred_at", "2021-10-06T12:00Z", actor="ai:raccolta", sealed=sealed)
    with pytest.raises(CorrectionRejectedError, match="periodo sigillato"):
        _plan(C, "duplicate_of", A, actor="ai:raccolta", sealed=sealed)
    assert _plan(A, "occurred_at", "2021-10-06T12:00Z", sealed=sealed).crosses_holdout
    p = _plan(A, "occurred_at", "2021-10-03T12:00Z", actor="ai:raccolta", sealed=sealed)
    assert not p.crosses_holdout


def test_an_id_in_two_hazards_needs_the_hazard() -> None:
    reports = [
        _s("x:010025", _d(2024, 10, 1), fonte="cronaca", hazard=HazardType.FLOOD),
        _s("x:010025", _d(2024, 10, 1), fonte="cronaca", hazard=HazardType.WILDFIRE),
    ]
    with pytest.raises(CorrectionRejectedError, match="più pericoli"):
        _plan("cronaca:x:010025", "duplicate_of", "", reports=reports)
    with pytest.raises(CorrectionRejectedError, match="niente da cambiare"):
        _plan("cronaca:x:010025", "duplicate_of", "", reports=reports, hazard=HazardType.FLOOD)


def test_parse_value_types() -> None:
    assert parse_value("independent", False, now=NOW) is False
    assert parse_value("duplicate_of", "none", now=NOW) is None
    assert parse_value("istat_code", " 010025 ", now=NOW) == "010025"
    with pytest.raises(CorrectionRejectedError):
        parse_value("istat_code", 10025, now=NOW)
    with pytest.raises(CorrectionRejectedError):
        parse_value("occurred_at", 12, now=NOW)


# --- che fine hanno fatto: ogni correzione in vigore in un solo gruppo -------


def _buckets(report: CorrectionReport) -> list[int]:
    return [
        *report.applied,
        *report.filtered,
        *report.orphaned,
        *report.superseded,
        *report.no_effect,
    ]


def test_a_correction_overwritten_through_another_member_is_superseded() -> None:
    first, second = _c(A, "occurred_at", _d(2021, 10, 2)), _c(A2, "occurred_at", _d(2021, 10, 3))
    corrected = build_catalogue_report(REPORTS, CFG, corrections=[first, second])
    assert _by_id(corrected.events)[A].quando == _d(2021, 10, 3)
    assert corrected.corrections.superseded == (first.id,)
    assert corrected.corrections.applied == (second.id,)
    summary = corrected.summary()
    assert summary is not None and summary["corrections_superseded"] == [first.id]


def test_corrections_with_no_effect_have_their_own_bucket() -> None:
    off = _c(C, "independent", True)
    same_group = _c(A2, "duplicate_of", A)
    merged_away = _c(C, "occurred_at", _d(2021, 11, 21))
    into_b = _c(C, "duplicate_of", B)
    corr = [off, same_group, merged_away, into_b]
    report = build_catalogue_report(REPORTS, CFG, corrections=corr).corrections
    assert set(report.no_effect) == {off.id, same_group.id, merged_away.id}
    assert report.applied == (into_b.id,)
    # Col filtro acceso la stessa `independent` è applicata.
    report = build_catalogue_report(REPORTS, CFG, ONLY, TQ, corrections=[off]).corrections
    assert report.applied == (off.id,) and report.no_effect == ()


def test_an_event_dropped_by_quality_moves_its_corrections_to_filtered() -> None:
    corr = [_c(B, "occurred_at", _d(2021, 10, 6)), _c(C, "duplicate_of", A)]
    strict = TruthFilters(min_quality=TQ.max_score() + 1)
    corrected = build_catalogue_report(REPORTS, CFG, strict, TQ, corrections=corr)
    assert corrected.events == []
    assert corrected.corrections.applied == ()
    assert set(corrected.corrections.filtered) == {c.id for c in corr}


def test_the_buckets_add_up_to_the_corrections_in_force() -> None:
    corr = [
        _c(A, "occurred_at", _d(2021, 10, 2)),
        _c(A2, "occurred_at", _d(2021, 10, 3)),  # sostituisce la prima
        _c(A2, "occurred_at", _d(2021, 10, 3, 6)),  # stessa chiave: la prima non è in vigore
        _c(B, "independent", False),
        _c(C, "duplicate_of", "NR:non-ce"),
        _c("NR:zzz", "istat_code", "010099", region="it-liguria"),
        _c(B, "duplicate_of", A),
        _c(B, "istat_code", "010025", region="it-liguria"),  # fuso via: nessun effetto
    ]
    in_force = {c.id for c in effective(corr)}
    for filters in (TruthFilters(), ONLY, TruthFilters(min_quality=TQ.max_score() + 1)):
        report = build_catalogue_report(REPORTS, CFG, filters, TQ, corrections=corr).corrections
        ids = _buckets(report)
        assert len(ids) == len(set(ids)) == len(in_force)
        assert set(ids) == in_force
