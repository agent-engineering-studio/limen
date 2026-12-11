"""Le correzioni del catalogo per alluvione e incendio, i doppioni fra registri
diversi e la precisione di un evento spostato (#884). Puro."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.cli.backtest import effective_accuracy
from limen.cli.backtest_wildfire import Verita, sql_incendi
from limen.core import catalogo_verita as cv
from limen.core.event_corrections import (
    RELOCATED_GEOGRAPHIC_ACCURACY,
    CellPlace,
    Correction,
    CorrectionValue,
    ReportOverlay,
    VerificationRef,
    as_field,
    event_id,
    outside_duplicate_targets,
    plan_correction,
    polygon_date_moves,
    report_overlays,
    shifted_polygons,
    verification_overlays,
)
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import (
    CalibrationUse,
    TruthFilters,
    build_catalogue,
    build_catalogue_report,
    truth_quality,
)
from limen.data.repos.catalogo_verita_repo import (
    LandslideOverlay,
    PolygonOverlay,
    overlaid,
    overlaid_floods,
    staying_put,
)

CFG = cv.configurazione()
NOW = datetime(2026, 12, 11, tzinfo=UTC)
F, W, L = HazardType.FLOOD, HazardType.WILDFIRE, HazardType.LANDSLIDE
#: Le fonti dei tre pericoli tarate sempre: il filtro d'indipendenza le toglie.
TQ = truth_quality().model_copy(
    update={
        "calibration_use": {
            name: (CalibrationUse(hazard=h, yaml="x.yaml", keys=("k",), reference="prova"),)
            for name, h in (("ems", F), ("effis", W), ("catasti", W), ("cronaca", F))
        }
    }
)

_ids = iter(range(1, 10_000))


def _d(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, tzinfo=UTC)


def _s(
    hazard: HazardType, fonte: str, chiave: str, quando: datetime, istat: str
) -> cv.Segnalazione:
    return cv.Segnalazione(
        hazard=hazard,
        fonte=fonte,
        chiave=chiave,
        quando=quando,
        istat=istat,
        regione="it-emilia-romagna",
        precisione_ora="T3",
        precisione_luogo="P1",
    )


def _c(
    hazard: HazardType,
    ident: str,
    field: str,
    value: CorrectionValue,
    region: str | None = None,
) -> Correction:
    return Correction(
        hazard=hazard,
        event_id=ident,
        field=as_field(field),
        value=value,
        region=region,
        id=next(_ids),
    )


#: Alluvione: un'attivazione EMS su due comuni, la cronaca dello stesso giorno in
#: un terzo, e un'altra attivazione un mese dopo.
FLOODS = [
    _s(F, "ems", "EMSR1:037006", _d(2023, 5, 17), "037006"),
    _s(F, "ems", "EMSR1:039010", _d(2023, 5, 17), "039010"),
    _s(F, "cronaca", "alluvione-x:039014", _d(2023, 5, 16, 20), "039014"),
    _s(F, "ems", "EMSR2:037006", _d(2023, 6, 20), "037006"),
]
E1, E1B, CR, E2 = (
    "ems:EMSR1:037006",
    "ems:EMSR1:039010",
    "cronaca:alluvione-x:039014",
    ("ems:EMSR2:037006"),
)

#: Incendio: un perimetro EFFIS, la stessa area nel catasto regionale (un altro
#: registro, un altro comune per il punto interno) e un incendio di cronaca.
FIRES = [
    _s(W, "effis", "9001", _d(2024, 7, 10), "077014"),
    _s(W, "catasti", "catasto_bas:55", _d(2024, 7, 11), "077015"),
    _s(W, "cronaca", "incendio-y:077020", _d(2024, 8, 2, 15), "077020"),
]
EF, CA, CW = "effis:9001", "catasti:catasto_bas:55", "cronaca:incendio-y:077020"


def _by_id(events: list[cv.Evento]) -> dict[str, cv.Evento]:
    return {event_id(e): e for e in events}


# --- senza correzioni non cambia niente --------------------------------------


def test_no_corrections_leave_every_hazard_as_it_was() -> None:
    for reports in (FLOODS, FIRES):
        assert build_catalogue(reports, CFG, corrections=()) == cv.episodi(
            cv.deduplica(reports, CFG), CFG
        )
        for h in (F, W):
            assert polygon_date_moves(reports, CFG, [], h) == {}
    sql = "SELECT e.id FROM flood_events e WHERE e.event_time > $1"
    assert overlaid_floods(sql, None, 2) == (sql, [])
    assert overlaid_floods(sql, PolygonOverlay(F), 2) == (sql, [])
    for fonte in ("effis", "catasti", "tutte"):
        assert sql_incendi(Verita(fonte=fonte), PolygonOverlay(W), 6) == sql_incendi(
            Verita(fonte=fonte), None, 6
        )
    plain, extra = sql_incendi(Verita(fonte="tutte"), None, 6)
    assert extra == []
    assert plain == (
        "SELECT fire_date, area_ha, geom FROM v_fire_perimeters"
        " UNION ALL SELECT fire_date, area_ha, geom FROM catasti_incendi"
    )
    lsql = "SELECT e.id FROM landslide_events e"
    assert overlaid(lsql, LandslideOverlay(), 3) == (lsql, [])


# --- ogni correzione, per pericolo, nel catalogo -----------------------------


@pytest.mark.parametrize(
    ("reports", "hazard", "ident", "field", "value", "region"),
    [
        (FLOODS, F, E1, "occurred_at", _d(2023, 5, 16), None),
        (FLOODS, F, E1, "istat_code", "039010", "it-emilia-romagna"),
        (FLOODS, F, E1, "duplicate_of", CR, None),
        (FLOODS, F, E2, "independent", True, None),
        (FIRES, W, EF, "occurred_at", _d(2024, 7, 9), None),
        (FIRES, W, CA, "duplicate_of", EF, None),
        (FIRES, W, CW, "independent", False, None),
    ],
)
def test_every_field_is_accepted_for_flood_and_wildfire(
    reports: list[cv.Segnalazione],
    hazard: HazardType,
    ident: str,
    field: str,
    value: CorrectionValue,
    region: str | None,
) -> None:
    planned = plan_correction(
        reports, CFG, TQ, [], ident, field, value, actor="cli:prova", region=region, now=NOW
    )
    assert planned.correction.hazard is hazard
    assert planned.correction.event_id == ident


def test_flood_corrections_in_the_catalogue() -> None:
    corr = [
        _c(F, E2, "occurred_at", _d(2023, 6, 18)),
        _c(F, E1B, "istat_code", "037006", region="it-emilia-romagna"),
        _c(F, E1, "duplicate_of", CR),
    ]
    report = build_catalogue_report(FLOODS, CFG, corrections=corr)
    out = _by_id(report.events)
    assert out[E2].quando == _d(2023, 6, 18)
    assert out[E1B].istat == "037006"
    assert out[E1B].precisione_luogo == RELOCATED_GEOGRAPHIC_ACCURACY
    # L'EMS si fonde nella cronaca: un evento solo, con le due fonti.
    assert E1 not in out
    assert out[CR].fonti == ("cronaca", "ems")
    assert len(report.corrections.applied) == 3


def test_wildfire_corrections_in_the_catalogue() -> None:
    corr = [
        _c(W, CA, "duplicate_of", EF),
        _c(W, CW, "occurred_at", _d(2024, 8, 1, 15)),
    ]
    out = _by_id(build_catalogue(FIRES, CFG, corrections=corr))
    assert CA not in out
    assert out[EF].fonti == ("catasti", "effis")
    assert out[EF].segnalazioni == 2
    assert out[CW].quando == _d(2024, 8, 1, 15)


def test_independent_correction_keeps_a_flood_event_under_the_filter() -> None:
    only = TruthFilters(independent_only=True)
    assert build_catalogue(FLOODS, CFG, only, TQ) == []
    kept = build_catalogue(FLOODS, CFG, only, TQ, corrections=[_c(F, E2, "independent", True)])
    assert [event_id(e) for e in kept] == [E2]


# --- i poligoni dei backtest per cella ----------------------------------------


def test_a_flood_date_moves_the_polygons_of_that_activation_and_comune() -> None:
    moves = polygon_date_moves(FLOODS, CFG, [_c(F, E1, "occurred_at", _d(2023, 5, 16))], F)
    assert moves == {E1: timedelta(days=-1)}
    rows = [
        ("p1", E1, _d(2023, 5, 17)),
        ("p2", E1, _d(2023, 5, 19)),  # monitoraggio: tiene la sua distanza
        ("p3", E1B, _d(2023, 5, 17)),
    ]
    assert shifted_polygons(rows, moves) == {"p1": _d(2023, 5, 16), "p2": _d(2023, 5, 18)}


def test_a_date_on_the_press_report_of_the_group_moves_the_ems_polygons_too() -> None:
    same_day = [*FLOODS, _s(F, "cronaca", "alluvione-z:037006", _d(2023, 5, 17, 8), "037006")]
    corr = [_c(F, "cronaca:alluvione-z:037006", "occurred_at", _d(2023, 5, 15, 12))]
    assert polygon_date_moves(same_day, CFG, corr, F) == {E1: timedelta(days=-2)}


def test_duplicate_and_comune_do_not_touch_a_polygon() -> None:
    corr = [
        _c(F, E1, "duplicate_of", CR),
        _c(F, E1B, "istat_code", "037006", region="it-emilia-romagna"),
        _c(F, CR, "occurred_at", _d(2023, 5, 15)),
    ]
    # E1 è fuso nella cronaca: la data della cronaca non lo sposta; E1B cambia
    # comune ma il poligono sta dove l'acqua è stata vista.
    assert polygon_date_moves(FLOODS, CFG, corr, F) == {}


def test_wildfire_dates_move_only_the_regional_registries() -> None:
    corr = [
        _c(W, CA, "occurred_at", _d(2024, 7, 10)),
        _c(W, EF, "occurred_at", _d(2024, 7, 8)),
    ]
    moves = polygon_date_moves(FIRES, CFG, corr, W)
    assert moves == {CA: timedelta(days=-1)}
    times = shifted_polygons([("catasto_bas:55", CA, _d(2024, 7, 11))], moves)
    assert times == {"catasto_bas:55": _d(2024, 7, 10)}
    overlay = PolygonOverlay(W, times, "abc")
    effis_only, extra = sql_incendi(Verita(fonte="effis"), overlay, 6)
    assert extra == [] and "catasti" not in effis_only
    sql, extra = sql_incendi(Verita(fonte="tutte"), overlay, 6)
    assert "LEFT JOIN unnest($6::text[], $7::timestamptz[])" in sql
    assert "FROM v_fire_perimeters UNION ALL" in sql
    assert extra == [["catasto_bas:55"], [_d(2024, 7, 10)]]


def test_overlaid_floods_rewrites_the_table_and_appends_the_parameters() -> None:
    overlay = PolygonOverlay(F, {"p2": _d(2023, 5, 18), "p1": _d(2023, 5, 16)})
    sql, extra = overlaid_floods(
        "SELECT g.id FROM flood_events e JOIN grid_cells g ON true WHERE g.aoi_id = $1",
        overlay,
        4,
    )
    assert "FROM flood_events e" not in sql
    assert "unnest($4::text[], $5::timestamptz[])" in sql
    assert extra == [["p1", "p2"], [_d(2023, 5, 16), _d(2023, 5, 18)]]
    with pytest.raises(ValueError, match="senza alias"):
        overlaid_floods("SELECT count(*) FROM flood_events", overlay, 1)
    assert "1 poligoni" in PolygonOverlay(F, {"p": NOW}, "0123456789abcdef").describe()


# --- doppioni fra registri diversi --------------------------------------------

_V_LANDSLIDE = VerificationRef("frana-a", L, _d(2024, 3, 2), ("010025",), "T2")
_V_FLOOD = VerificationRef("alluvione-x", F, _d(2023, 5, 16, 20), ("039014",), "T3")
STAMPA = "stampa:stampa:frana-a"
ITALICA = "IR:12345"


def test_a_press_landslide_merged_into_italica() -> None:
    corr = [_c(L, STAMPA, "duplicate_of", ITALICA)]
    assert outside_duplicate_targets([_V_LANDSLIDE, _V_FLOOD], corr) == {L: {ITALICA}}
    # Senza la destinazione presente non si fonde niente: resta com'è.
    assert verification_overlays([_V_LANDSLIDE], CFG, corr) == {}
    got = verification_overlays([_V_LANDSLIDE], CFG, corr, external={L: {ITALICA}})
    assert got["frana-a"].merged


def test_a_press_flood_merged_into_an_ems_event() -> None:
    corr = [_c(F, CR, "duplicate_of", E1)]
    assert outside_duplicate_targets([_V_FLOOD], corr) == {F: {E1}}
    got = verification_overlays([_V_FLOOD], CFG, corr, external={F: {E1}})
    assert got["alluvione-x"].merged
    # Il pericolo conta: un id di un altro pericolo non fonde.
    assert verification_overlays([_V_FLOOD], CFG, corr, external={L: {E1}}) == {}


def test_a_verification_duplicate_of_another_verification_is_not_external() -> None:
    other = VerificationRef("frana-b", L, _d(2024, 3, 2), ("010025",), "T2")
    corr = [_c(L, STAMPA, "duplicate_of", "stampa:stampa:frana-b")]
    assert outside_duplicate_targets([_V_LANDSLIDE, other], corr) == {}


def test_report_overlays_merge_into_an_external_target_only_when_named() -> None:
    reports = [_s(L, "stampa", "stampa:frana-a", _d(2024, 3, 2), "010025")]
    corr = [_c(L, STAMPA, "duplicate_of", ITALICA)]
    assert report_overlays(reports, CFG, corr, L) == {}
    assert report_overlays(reports, CFG, corr, L, external={ITALICA}) == {
        STAMPA: ReportOverlay(merged=True)
    }


def test_cross_registry_duplicate_merges_in_the_catalogue() -> None:
    reports = [
        _s(L, "stampa", "stampa:frana-a", _d(2024, 3, 2), "010025"),
        _s(L, "IR", "12345", _d(2024, 3, 9), "010030"),
    ]
    out = _by_id(
        build_catalogue(reports, CFG, corrections=[_c(L, STAMPA, "duplicate_of", ITALICA)])
    )
    assert list(out) == [ITALICA]
    assert out[ITALICA].fonti == ("IR", "stampa")


# --- precisione di luogo dell'evento spostato ----------------------------------


def test_a_moved_landslide_row_reads_at_the_comune_precision() -> None:
    overlay = LandslideOverlay(
        overlays={"IR:1": ReportOverlay(istat="010030", region="it-liguria")},
        relocated={"IR:1": CellPlace("c1", "it-liguria", 8.9, 44.4)},
    )
    sql, extra = overlaid("SELECT e.geographic_accuracy FROM landslide_events e", overlay, 1)
    assert f"ELSE '{RELOCATED_GEOGRAPHIC_ACCURACY}' END" in sql
    assert "CASE WHEN u.lon IS NULL THEN e.geographic_accuracy" in sql
    assert extra[1] == ["IR:1"]


def test_a_comune_correction_sets_the_event_precision_not_the_reports() -> None:
    corr = [_c(F, E1B, "istat_code", "037006", region="it-emilia-romagna")]
    out = _by_id(build_catalogue(FLOODS, CFG, corrections=corr))
    assert out[E1B].precisione_luogo == RELOCATED_GEOGRAPHIC_ACCURACY
    assert out[E2].precisione_luogo == "P1"
    assert FLOODS[1].precisione_luogo == "P1"


def test_relocated_precision_is_the_comune_code() -> None:
    assert RELOCATED_GEOGRAPHIC_ACCURACY in CFG.precisione_luogo


def test_a_duplicate_of_a_verification_outside_the_rows_is_not_external() -> None:
    corr = [
        _c(F, CR, "duplicate_of", "cronaca:alluvione-senza-punto:039014"),
        _c(L, STAMPA, "duplicate_of", "stampa:stampa:frana-senza-punto"),
    ]
    assert outside_duplicate_targets([_V_LANDSLIDE, _V_FLOOD], corr) == {}


def test_the_backtest_filters_a_moved_event_at_the_comune_precision() -> None:
    overlay = LandslideOverlay(
        overlays={
            "IR:1": ReportOverlay(istat="010030", region="it-liguria"),
            "IR:2": ReportOverlay(occurred_at=_d(2024, 3, 1)),
        }
    )
    assert effective_accuracy("IR:1", "P1", overlay) == RELOCATED_GEOGRAPHIC_ACCURACY
    assert effective_accuracy("IR:2", "P1", overlay) == "P1"
    assert effective_accuracy("IR:3", None, overlay) is None


def test_a_group_member_already_in_the_new_comune_does_not_move() -> None:
    reports = [
        _s(L, "IR", "1", _d(2024, 3, 2), "010025"),
        _s(L, "franeitalia", "fi1", _d(2024, 3, 2), "010030"),
    ]
    moved = ReportOverlay(istat="010030", region="it-liguria")
    dated = ReportOverlay(occurred_at=_d(2024, 3, 1), istat="010030", region="it-liguria")
    assert staying_put(reports, {"IR:1": moved, "franeitalia:fi1": moved}) == {"1": moved}
    assert staying_put(reports, {"franeitalia:fi1": dated}) == {
        "fi1": ReportOverlay(occurred_at=_d(2024, 3, 1))
    }
