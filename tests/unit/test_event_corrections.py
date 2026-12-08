"""Le correzioni del catalogo della verità come strato sopra le fonti (#884). Puro."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from limen.core import catalogo_verita as cv
from limen.core.event_corrections import (
    Correction,
    CorrectionRejectedError,
    CorrectionValue,
    apply_corrections,
    as_field,
    event_id,
    parse_value,
    plan_correction,
)
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import TruthFilters, build_catalogue

CFG = cv.configurazione()
NOW = datetime(2026, 12, 8, tzinfo=UTC)
L = HazardType.LANDSLIDE


def _d(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, tzinfo=UTC)


def _s(chiave: str, quando: datetime, istat: str = "010025", fonte: str = "NR") -> cv.Segnalazione:
    return cv.Segnalazione(
        hazard=L,
        fonte=fonte,
        chiave=chiave,
        quando=quando,
        istat=istat,
        regione="it-liguria",
        precisione_ora="T3",
        precisione_luogo="P10",
    )


#: Tre frane in Liguria: due a un giorno di distanza (stesso episodio), una un mese dopo.
REPORTS = [
    _s("a", _d(2021, 10, 4), "010025"),
    _s("b", _d(2021, 10, 5), "010030", fonte="franeitalia"),
    _s("c", _d(2021, 11, 20), "010040"),
]
A, B, C = "NR:a", "franeitalia:b", "NR:c"


def _c(ident: str, field: str, value: CorrectionValue, region: str | None = None) -> Correction:
    return Correction(hazard=L, event_id=ident, field=as_field(field), value=value, region=region)


def _by_id(events: list[cv.Evento]) -> dict[str, cv.Evento]:
    return {event_id(e): e for e in events}


def test_no_corrections_is_the_same_catalogue_and_fingerprint() -> None:
    plain = cv.episodi(cv.deduplica(REPORTS, CFG), CFG)
    assert build_catalogue(REPORTS, CFG, corrections=()) == plain
    filtered = build_catalogue(REPORTS, CFG, TruthFilters(min_quality=0), corrections=())
    assert cv.impronta(filtered, CFG) == cv.impronta(plain, CFG)


def test_occurred_at_and_istat_code_replace_time_and_comune() -> None:
    corr = [
        _c(C, "occurred_at", _d(2021, 10, 6)),
        _c(A, "istat_code", "099001", region="it-emilia-romagna"),
    ]
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=corr))
    assert out[C].quando == _d(2021, 10, 6)
    # C ora cade a un giorno da B: stesso episodio.
    assert out[C].episodio == out[B].episodio
    assert (out[A].istat, out[A].regione) == ("099001", "it-emilia-romagna")
    assert out[A].episodio != out[B].episodio


def test_latest_correction_wins_and_a_revert_restores_the_fingerprint() -> None:
    base = cv.impronta(build_catalogue(REPORTS, CFG), CFG)
    moved = [_c(A, "occurred_at", _d(2021, 9, 1))]
    assert cv.impronta(build_catalogue(REPORTS, CFG, corrections=moved), CFG) != base
    reverted = [*moved, _c(A, "occurred_at", _d(2021, 10, 4))]
    assert cv.impronta(build_catalogue(REPORTS, CFG, corrections=reverted), CFG) == base


def test_duplicate_of_merges_into_the_target() -> None:
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=[_c(C, "duplicate_of", A)]))
    assert C not in out
    assert out[A].fonti == ("NR",) and out[A].segnalazioni == 2
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=[_c(B, "duplicate_of", A)]))
    assert out[A].fonti == ("NR", "franeitalia")


def test_duplicate_chain_follows_and_a_missing_target_drops() -> None:
    corr = [_c(C, "duplicate_of", B), _c(B, "duplicate_of", A)]
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=corr))
    assert set(out) == {A} and out[A].segnalazioni == 3
    events, _ = apply_corrections(cv.deduplica(REPORTS, CFG), [_c(C, "duplicate_of", "NR:non-ce")])
    assert C not in _by_id(events)
    # null separa di nuovo
    back = [_c(C, "duplicate_of", A), _c(C, "duplicate_of", None)]
    assert C in _by_id(build_catalogue(REPORTS, CFG, corrections=back))


def test_independent_makes_its_own_episode_and_false_undoes_it() -> None:
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=[_c(B, "independent", True)]))
    assert out[B].episodio != out[A].episodio
    assert out[B].periodo == "prova"
    undone = [_c(B, "independent", True), _c(B, "independent", False)]
    out = _by_id(build_catalogue(REPORTS, CFG, corrections=undone))
    assert out[B].episodio == out[A].episodio


def test_corrections_on_unknown_events_do_nothing() -> None:
    plain = build_catalogue(REPORTS, CFG)
    corr = [_c("NR:zzz", "occurred_at", _d(2020, 1, 1)), _c("NR:zzz", "independent", True)]
    assert build_catalogue(REPORTS, CFG, corrections=corr) == plain


# --- validazione -----------------------------------------------------------

EVENTS = cv.deduplica(REPORTS, CFG)


def test_plan_takes_the_old_value_from_the_corrected_view() -> None:
    p = plan_correction(
        EVENTS, [], A, "occurred_at", "2021-10-03T08:00+00:00", region=None, now=NOW
    )
    assert p.old_value == _d(2021, 10, 4) and p.new_value == _d(2021, 10, 3, 8)
    prior = [_c(A, "occurred_at", _d(2021, 10, 3, 8))]
    p = plan_correction(EVENTS, prior, A, "occurred_at", "2021-10-04T12:00Z", region=None, now=NOW)
    assert p.old_value == _d(2021, 10, 3, 8)
    p = plan_correction(EVENTS, [], B, "independent", "true", region=None, now=NOW)
    assert (p.old_value, p.new_value) == (False, True)


@pytest.mark.parametrize(
    ("ident", "field", "value", "region", "match"),
    [
        (A, "comune", "x", None, "campo non correggibile"),
        ("NR:zzz", "independent", True, None, "non nel catalogo"),
        (A, "duplicate_of", A, None, "sé stesso"),
        (A, "duplicate_of", "NR:zzz", None, "non nel catalogo"),
        (A, "istat_code", "999999", None, "comune non noto"),
        (A, "occurred_at", "2021-10-04", None, "fuso"),
        (A, "occurred_at", "1850-01-01T00:00Z", None, "plausibile"),
        (A, "occurred_at", "2027-06-01T00:00Z", None, "plausibile"),
        (A, "occurred_at", "ieri", None, "non leggibile"),
        (A, "independent", "forse", None, "vero o falso"),
        (A, "istat_code", "010025", "it-liguria", "niente da cambiare"),
    ],
)
def test_plan_rejects(
    ident: str, field: str, value: object, region: str | None, match: str
) -> None:
    with pytest.raises(CorrectionRejectedError, match=match):
        plan_correction(EVENTS, [], ident, field, value, region=region, now=NOW)


def test_plan_rejects_a_duplicate_cycle() -> None:
    prior = [_c(B, "duplicate_of", A)]
    with pytest.raises(CorrectionRejectedError, match="tondo"):
        plan_correction(EVENTS, prior, A, "duplicate_of", B, region=None, now=NOW)


def test_a_duplicate_can_be_separated_again() -> None:
    prior = [_c(B, "duplicate_of", A)]
    p = plan_correction(EVENTS, prior, B, "duplicate_of", "", region=None, now=NOW)
    assert (p.old_value, p.new_value) == (A, None)


def test_parse_value_types() -> None:
    assert parse_value("independent", False, now=NOW) is False
    assert parse_value("duplicate_of", "none", now=NOW) is None
    assert parse_value("istat_code", " 010025 ", now=NOW) == "010025"
