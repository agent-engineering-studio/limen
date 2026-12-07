"""La tassonomia della failure intelligence (#832): cause dal breakdown salvato.

I ``factors`` sono righe vere del registro delle verifiche (Monterosso, Lodi,
Barga), così il classificatore si prova sulla forma che il database scrive.
"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from limen.cli import failure_report
from limen.core.failure_intelligence import (
    Cause,
    DiagnosisParams,
    as_record,
    class_cutoff,
    decompose,
    diagnose_alert,
    diagnose_event,
    tally,
    target_class,
)
from limen.core.models.hazard import HazardType
from limen.core.scoring.regional_thresholds import (
    ClassCutoffs,
    ClassRange,
    HazardThresholds,
    load_hazard_thresholds,
    load_regional_thresholds,
)

LAND = HazardType.LANDSLIDE
FLOOD = HazardType.FLOOD
FIRE = HazardType.WILDFIRE

MONTEROSSO: dict[str, Any] = {
    "e": 0.0,
    "f": 0.0,
    "h": 0.0,
    "m": 0.34692318668623173,
    "s": 0.9141764068603515,
    "meteo_terms": {
        "api_factor": 0.6505975109202555,
        "caine_norm": 0.32243263336875233,
        "snow_factor": 0.0,
        "soil_factor": 0.02659699357686586,
        "caine_excess": 0.32243263336875233,
        "riduzione_sismica": 0.0,
        "measured_overrides": [],
    },
    "static_terms": {
        "pai": 1.0,
        "slope": 0.7805880228678386,
        "susc_ispra": 0.0,
        "iffi_density": 1.0,
        "litho_weight": 0.8,
    },
}

LODI: dict[str, Any] = {
    "mapped": True,
    "fluvial": 0.0,
    "pluvial": 0.048251114517338746,
    "rain_mm": 42.911031913757334,
    "susceptibility": 0.8,
    "discharge_ratio": 1.4431423611111112,
    "rain_observed_mm": 4.211031913757324,
    "months_since_fire": None,
    "rain_threshold_mm": 40.0,
    "rain_saturation_mm": 120.0,
    "rain_observed_years": 1.0,
    "post_fire_multiplier": 1.0,
    "pluvial_susceptibility": 0.8,
}

BARGA: dict[str, Any] = {
    "fuel": 0.79,
    "slope": 0.908616474696568,
    "spinup": False,
    "fwi_norm": 0.09303753431796052,
    "fire_weather": {
        "dc": 5.41,
        "bui": 3.68,
        "day": "2026-12-05",
        "dmc": 3.95,
        "fwi": 4.65,
        "isi": 6.84,
        "ffmc": 91.29,
        "chain_days": 249,
    },
}

_T = datetime(2026, 11, 19, 11, tzinfo=UTC)


def _t(h: HazardType) -> HazardThresholds:
    return load_hazard_thresholds(h)


def _landslide_score(f: dict[str, Any]) -> float:
    w = load_regional_thresholds().weights
    return float(
        w.static * f["s"]
        + w.meteo * f["m"]
        + w.seismic * f["e"]
        + w.fire * f["f"]
        + w.hydrology * f["h"]
    )


def _misura(
    *,
    fondo: str | None,
    picco: dict[str, Any] | None = None,
    corse: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "evento": _T.isoformat(),
        "storico_dal": "2026-11-06T00:00:00+00:00",
        "partizioni_dal": "2026-11-06",
        "celle": 11,
        "fondo_classe_max": fondo,
        "classe_prevista_max": None,
        "adesso_picco": picco,
        "corse": corse or [],
        **extra,
    }


def _picco(fattori: dict[str, Any], score: float, classe: str = "Moderate") -> dict[str, Any]:
    return {
        "t": "2026-11-19T08:00:00+00:00",
        "cella": "c1",
        "score": score,
        "classe": classe,
        "fattori": fattori,
    }


def _event(hazard: HazardType, misura: dict[str, Any], **kw: Any) -> Any:
    return diagnose_event(
        slug="e",
        hazard=hazard,
        esito=kw.pop("esito", "mancata"),
        misura=misura,
        thresholds=kw.pop("thresholds", _t(hazard)),
        **kw,
    )


# --- scomposizione -----------------------------------------------------------


def test_landslide_decomposition_rebuilds_the_stored_score() -> None:
    score = _landslide_score(MONTEROSSO)
    d = decompose(LAND, MONTEROSSO, score, _t(LAND))
    assert d is not None
    assert d.residual < 1e-9
    assert d.trigger_name == "meteo"
    assert d.static_part == pytest.approx(0.35 * MONTEROSSO["s"])
    assert d.ceiling == pytest.approx(0.35 * MONTEROSSO["s"] + 0.40)
    assert d.trigger_needed(0.55) == pytest.approx((0.55 - 0.35 * MONTEROSSO["s"]) / 0.40)
    assert d.trigger_needed(0.75) is None


def test_flood_and_wildfire_decompositions_rebuild_the_stored_score() -> None:
    fl = decompose(FLOOD, LODI, 0.8 * LODI["pluvial"], _t(FLOOD))
    assert fl is not None and fl.residual < 1e-9
    assert fl.trigger_name == "pluvial" and fl.ceiling == pytest.approx(0.8)
    fi = decompose(FIRE, BARGA, 0.08, _t(FIRE))
    assert fi is not None
    assert fi.trigger_name == "fwi"
    assert fi.reconstructed == pytest.approx(fi.trigger * fi.predisposition)


def test_unreadable_factors_decompose_to_none() -> None:
    assert decompose(FLOOD, {"nonsense": 1}, 0.1, _t(FLOOD)) is None


def test_target_class_is_one_above_background_and_at_least_moderate() -> None:
    assert target_class(None) == "Moderate"
    assert target_class("Low") == "Moderate"
    assert target_class("Moderate") == "High"
    assert target_class("High") == "VeryHigh"
    assert target_class("VeryHigh") is None


# --- eventi mancati ----------------------------------------------------------


def test_rain_below_what_was_needed_is_trigger_below_threshold() -> None:
    score = _landslide_score(MONTEROSSO)
    d = _event(LAND, _misura(fondo="Moderate", picco=_picco(MONTEROSSO, score)))
    assert d.kind == "missed"
    assert d.cause is Cause.TRIGGER_BELOW_THRESHOLD
    assert d.target == "High"
    assert d.gap == pytest.approx(0.55 - score)
    assert d.trigger_needed is not None and d.trigger_needed > MONTEROSSO["m"]


def test_background_out_of_reach_is_background_ceiling() -> None:
    # Fondo Alto: serve Molto alto, e 0,35·S + 0,40 non arriva a 0,75.
    score = _landslide_score(MONTEROSSO)
    d = _event(LAND, _misura(fondo="High", picco=_picco(MONTEROSSO, score)))
    assert d.cause is Cause.BACKGROUND_CEILING
    assert d.trigger_needed is None


def test_background_already_at_the_top_is_background_ceiling() -> None:
    score = _landslide_score(MONTEROSSO)
    d = _event(LAND, _misura(fondo="VeryHigh", picco=_picco(MONTEROSSO, score)))
    assert d.cause is Cause.BACKGROUND_CEILING
    assert d.target is None


def test_low_susceptibility_is_low_predisposition_and_unmapped_is_its_own() -> None:
    t = _t(FLOOD)
    sotto = class_cutoff(t, "Moderate") * 0.8
    mapped = {**LODI, "susceptibility": sotto, "pluvial_susceptibility": sotto}
    d = _event(FLOOD, _misura(fondo="None", picco=_picco(mapped, sotto * LODI["pluvial"], "None")))
    assert d.cause is Cause.LOW_PREDISPOSITION
    unmapped = {**mapped, "mapped": False}
    d = _event(
        FLOOD, _misura(fondo="None", picco=_picco(unmapped, sotto * LODI["pluvial"], "None"))
    )
    assert d.cause is Cause.STATIC_UNMAPPED
    assert "unmapped" in d.flags


def test_score_cut_at_the_gate_ceiling_is_trigger_gate() -> None:
    f = deepcopy(MONTEROSSO)
    f["m"] = 0.30
    f["meteo_terms"]["caine_norm"] = 0.2
    f["meteo_terms"]["caine_excess"] = 0.2
    gate = load_regional_thresholds().cancello_innesco
    assert gate is not None
    assert _landslide_score(f) > gate.tetto
    d = _event(LAND, _misura(fondo="None", picco=_picco(f, gate.tetto, "Low")))
    assert d.cause is Cause.TRIGGER_GATE
    assert "near_threshold" in d.flags


def test_rain_not_measured_is_unmeasured_not_calm() -> None:
    f = deepcopy(MONTEROSSO)
    f["meteo_terms"]["segnali"] = {"pioggia": False}
    d = _event(
        LAND,
        _misura(fondo="Moderate", picco=_picco(f, _landslide_score(f)), adesso_non_misurato=3),
    )
    assert d.cause is Cause.UNMEASURED


def test_measured_forecast_wins_over_a_higher_unmeasured_sweep() -> None:
    nm = deepcopy(MONTEROSSO)
    nm["meteo_terms"]["segnali"] = {"pioggia": False}
    nm["m"] = 0.6
    corsa = {
        "run_at": "2026-11-18T02:00:00+00:00",
        "horizon_h": 24,
        "cella": "c2",
        "classe": "Moderate",
        "score": _landslide_score(MONTEROSSO),
        "fattori": MONTEROSSO,
    }
    d = _event(
        LAND,
        _misura(fondo="Moderate", picco=_picco(nm, _landslide_score(nm), "High"), corse=[corsa]),
    )
    assert d.cause is Cause.TRIGGER_BELOW_THRESHOLD
    assert d.evidence is not None and d.evidence.source == "forecast"


def test_threshold_reached_only_in_the_sweep_is_late_signal() -> None:
    score = _landslide_score(MONTEROSSO)
    d = _event(LAND, _misura(fondo="Low", picco=_picco(MONTEROSSO, score)))
    assert score >= 0.35
    assert d.cause is Cause.LATE_SIGNAL


def test_no_breakdown_is_no_evidence() -> None:
    d = _event(FIRE, _misura(fondo="None"))
    assert d.cause is Cause.NO_EVIDENCE


def test_cutoffs_come_from_the_yaml() -> None:
    """Abbassare la soglia di Alto nello YAML cambia la diagnosi: nessuna
    costante nel classificatore."""
    t = _t(LAND)
    c = t.classes
    moved = t.model_copy(
        update={
            "classes": ClassCutoffs(
                none=c.none,
                low=c.low,
                moderate=ClassRange(lo=c.moderate.lo, hi=0.45),
                high=ClassRange(lo=0.45, hi=c.high.hi),
                very_high=c.very_high,
            )
        }
    )
    score = _landslide_score(MONTEROSSO)
    misura = _misura(fondo="Moderate", picco=_picco(MONTEROSSO, score))
    assert _event(LAND, misura).cause is Cause.TRIGGER_BELOW_THRESHOLD
    assert _event(LAND, misura, thresholds=moved).cause is Cause.LATE_SIGNAL


def test_inconsistent_score_is_flagged_not_explained() -> None:
    d = _event(LAND, _misura(fondo="Moderate", picco=_picco(MONTEROSSO, 0.2, "Low")))
    assert "reconstruction_mismatch" in d.flags


def test_imprecise_place_and_neighbour_flags_travel() -> None:
    score = _landslide_score(MONTEROSSO)
    d = _event(
        LAND,
        _misura(fondo="Moderate", picco=_picco(MONTEROSSO, score)),
        precisione_ora="T3",
        precisione_luogo="P100",
        extra_flags=["neighbour_above"],
    )
    assert {"imprecise_place", "imprecise_time", "neighbour_above"} <= set(d.flags)


# --- non verificabili e colti ------------------------------------------------


def test_not_verifiable_maps_the_pipeline_reason() -> None:
    m = _misura(fondo=None)
    m["storico_dal"] = "2026-11-20T00:00:00+00:00"
    d = _event(LAND, m, esito="non_verificabile")
    assert d.kind == "not_verifiable"
    assert d.cause is Cause.HISTORY_MISSING
    m = _misura(fondo=None, celle=0)
    m["celle"] = 0
    assert _event(LAND, m, esito="non_verificabile").cause is Cause.NOT_ASSESSED


def test_hit_says_what_pushed_it() -> None:
    f = {**MONTEROSSO, "m": 0.9, "s": 0.6}
    d = _event(
        LAND,
        _misura(fondo="Moderate", picco=_picco(f, _landslide_score(f), "High")),
        esito="anticipata",
    )
    assert d.kind == "hit"
    assert d.cause is Cause.TRIGGER_DRIVEN


# --- allerte senza evento ----------------------------------------------------


def test_alert_on_a_predisposed_slope_is_predisposition_driven() -> None:
    f = {**MONTEROSSO, "m": 0.6}
    score = _landslide_score(f)
    d = diagnose_alert(
        case="011019:2026-11-19",
        hazard=LAND,
        score=score,
        level="High",
        factors=f,
        thresholds=_t(LAND),
    )
    assert d.kind == "alert_without_event"
    assert d.cause is Cause.PREDISPOSITION_DRIVEN
    f = {**MONTEROSSO, "s": 0.5, "m": 0.95}
    d = diagnose_alert(
        case="x",
        hazard=LAND,
        score=_landslide_score(f),
        level="High",
        factors=f,
        thresholds=_t(LAND),
    )
    assert d.cause is Cause.TRIGGER_DRIVEN


def test_multiplicative_alerts_are_trigger_driven_and_stale_rows_flagged() -> None:
    f = {**LODI, "pluvial": 0.8}
    d = diagnose_alert(
        case="x",
        hazard=FLOOD,
        score=0.70,
        level="VeryHigh",
        factors=f,
        thresholds=_t(FLOOD),
        factors_score=0.64,
    )
    assert d.cause is Cause.TRIGGER_DRIVEN
    assert "stale_factors" in d.flags
    assert "reconstruction_mismatch" not in d.flags
    assert "near_threshold" in d.flags


def test_alert_without_factors_is_unknown() -> None:
    d = diagnose_alert(
        case="x", hazard=FIRE, score=0.5, level="High", factors=None, thresholds=_t(FIRE)
    )
    assert d.cause is Cause.UNKNOWN


def test_params_change_the_reading_not_the_numbers() -> None:
    f = {**MONTEROSSO, "m": 0.6}
    score = _landslide_score(f)
    strict = DiagnosisParams(static_share_majority=0.9)
    d = diagnose_alert(
        case="x",
        hazard=LAND,
        score=score,
        level="High",
        factors=f,
        thresholds=_t(LAND),
        params=strict,
    )
    assert d.cause is Cause.TRIGGER_DRIVEN


# --- report ------------------------------------------------------------------


def test_report_and_dossier_are_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(failure_report, "REPORTS_DIR", tmp_path)
    score = _landslide_score(MONTEROSSO)
    diagnoses = [
        _event(LAND, _misura(fondo="Moderate", picco=_picco(MONTEROSSO, score)), when=_T),
        diagnose_alert(
            case="x",
            hazard=FLOOD,
            score=0.7,
            level="VeryHigh",
            factors=LODI,
            thresholds=_t(FLOOD),
            when=_T,
            place="Lodi",
        ),
    ]
    assert tally(diagnoses)[("missed", "landslide", "trigger_below_threshold")] == 1
    out = failure_report.write_report(
        diagnoses, dal=None, al=None, alerts_from=_T, params=DiagnosisParams(), radius_km=10
    )
    testo = out.read_text(encoding="utf-8")
    assert "trigger_below_threshold" in testo and "Provenienza" in testo
    dossier = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert [r["kind"] for r in dossier] == ["missed", "alert_without_event"]
    assert dossier[0] == json.loads(json.dumps(as_record(diagnoses[0]), default=str))


def test_caine_instead_of_the_relative_cumulata_is_flagged() -> None:
    score = _landslide_score(MONTEROSSO)
    d = _event(LAND, _misura(fondo="Moderate", picco=_picco(MONTEROSSO, score)))
    assert "caine_fallback" in d.flags
    f = deepcopy(MONTEROSSO)
    f["meteo_terms"]["cumulata_norm"] = 0.3
    d = _event(LAND, _misura(fondo="Moderate", picco=_picco(f, score)))
    assert "caine_fallback" not in d.flags
