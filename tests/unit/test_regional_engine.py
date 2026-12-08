"""Lo sfidante frane per regione e l'affidabilità del dato (#828).

Il punto che regge tutto il resto: senza override lo sfidante è il V1, byte
per byte. Poi la precedenza degli override, il registry, e il resolver che
non lascia mai a uno sfidante il posto del champion.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from limen_common import Reliability
from pydantic import ValidationError

from limen.config.settings import ScoringEngineKind, ScoringMode, Settings
from limen.core.dati_di_base import DatoDiBase, StatoDato
from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    CellFeatureBundle,
    ComponentBreakdown,
    DynamicInputs,
    RainfallSample,
    RainfallSeries,
    StaticFactors,
)
from limen.core.scoring import regional as regional_mod
from limen.core.scoring import registry
from limen.core.scoring.engine import MultiFactorScoringEngine
from limen.core.scoring.regional import (
    RegionalConfig,
    RegionalLandslideEngine,
    apply_overrides,
    load_regional_config,
)
from limen.core.scoring.regional_thresholds import load_regional_thresholds
from limen.core.scoring.registry import registered_breakdown, resolve
from limen.core.scoring.reliability import (
    cell_reliability,
    radar_coverage,
    reliability_from_factors,
    reliability_weight,
)
from limen.core.scoring.resolver import (
    challenger_kind,
    champion_kind,
    resolve_challenger,
    resolve_scoring_engine,
)

T0 = datetime(2026, 10, 1, 12, tzinfo=UTC)
PROVENANCE = {
    "fitted_on": "test",
    "period": "2018-01-01/2023-12-31",
    "data": "sintetici",
}


def _bundle(
    aoi: str, cell: str, *, rain: list[float] | None, slope: float = 30.0
) -> CellFeatureBundle:
    samples: tuple[RainfallSample, ...] = ()
    if rain:
        start = T0 - timedelta(hours=len(rain))
        samples = tuple(
            RainfallSample(timestamp=start + timedelta(hours=i), precipitation_mm=v)
            for i, v in enumerate(rain)
        )
    static = StaticFactors(cell_id=cell, slope_deg=slope, iffi_density_500=3.0, pai_class_norm=0.5)
    return CellFeatureBundle(
        aoi_id=aoi,
        cell_id=cell,
        static=static,
        dynamic=DynamicInputs(
            valuation_time=T0,
            rainfall=RainfallSeries(samples=samples),
            api_30_mm=80.0,
            soil_moisture_0_7=0.3,
        ),
    )


BUNDLES = [
    _bundle("it-liguria", "c1", rain=[12, 15, 20, 18, 10, 6]),
    _bundle("it-liguria", "c2", rain=None),
    _bundle("it-puglia", "c3", rain=[2, 1, 0, 0, 3, 1], slope=8.0),
    _bundle("it-basilicata", "c4", rain=[30, 40, 35, 20, 10, 5], slope=40.0),
]


def _config(tmp_path: Path, payload: dict[str, Any]) -> RegionalConfig:
    path = tmp_path / "regional.yaml"
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return load_regional_config(path)


# ---------------------------------------------------------------------------
# Invarianza del V1
# ---------------------------------------------------------------------------
def test_regional_engine_is_byte_identical_to_v1_without_overrides() -> None:
    base = load_regional_thresholds()
    v1 = MultiFactorScoringEngine(base)
    sfidante = resolve(HazardType.LANDSLIDE, ScoringEngineKind.REGIONAL)
    for b in BUNDLES:
        assert sfidante.score(b).model_dump_json() == v1.score(b).model_dump_json()


def test_damping_alone_does_not_move_anything(tmp_path: Path) -> None:
    base = load_regional_thresholds()
    v1 = MultiFactorScoringEngine(base)
    cfg = _config(tmp_path, {"version": 1, "reliability": {"damping": 1.0}, "regions": {}})
    sfidante = RegionalLandslideEngine(base, cfg)
    for b in BUNDLES:
        assert sfidante.score(b).model_dump_json() == v1.score(b).model_dump_json()


def test_unlisted_regions_stay_v1_when_another_region_is_overridden(tmp_path: Path) -> None:
    base = load_regional_thresholds()
    v1 = MultiFactorScoringEngine(base)
    cfg = _config(
        tmp_path,
        {
            "version": 1,
            "regions": {
                "it-liguria": {
                    "provenance": PROVENANCE,
                    "overrides": {"static": {"slope_saturation_deg": 20.0}},
                }
            },
        },
    )
    sfidante = RegionalLandslideEngine(base, cfg)
    for b in BUNDLES:
        if b.aoi_id != "it-liguria":
            assert sfidante.score(b).model_dump_json() == v1.score(b).model_dump_json()


def test_the_shipped_config_has_no_override_and_no_damping() -> None:
    """Lo shadow con il file del pacchetto misura il V1: nessun numero tarato a mano."""
    cfg = load_regional_config()
    assert cfg.regions == {}
    assert cfg.reliability.damping == 0.0


# ---------------------------------------------------------------------------
# Precedenza degli override
# ---------------------------------------------------------------------------
def test_override_wins_and_a_missing_parameter_keeps_the_base_value() -> None:
    base = load_regional_thresholds()
    fuso = apply_overrides(base, {"static": {"slope_saturation_deg": 20.0}})
    assert fuso.static.slope_saturation_deg == 20.0
    assert fuso.static.iffi_density_saturation == base.static.iffi_density_saturation
    assert fuso.static.weights == base.static.weights
    assert fuso.caine == base.caine
    assert fuso.classes == base.classes


def test_no_overrides_returns_the_base_object() -> None:
    base = load_regional_thresholds()
    assert apply_overrides(base, {}) is base


def test_the_override_applies_to_its_region_only(tmp_path: Path) -> None:
    base = load_regional_thresholds()
    cfg = _config(
        tmp_path,
        {
            "version": 3,
            "regions": {
                "it-liguria": {
                    "provenance": PROVENANCE,
                    "overrides": {"static": {"slope_saturation_deg": 20.0}},
                }
            },
        },
    )
    sfidante = RegionalLandslideEngine(base, cfg)
    v1 = MultiFactorScoringEngine(base)
    b = BUNDLES[0]
    regionale, campione = sfidante.score(b), v1.score(b)
    assert regionale.breakdown.s > campione.breakdown.s
    assert regionale.score > campione.score
    assert regionale.model_version == f"{base.model_version}+regional:it-liguria"
    assert sfidante.route("it-liguria") == "it-liguria"
    assert sfidante.route("it-puglia") is None
    assert sfidante.model_version == f"{base.model_version}+regional-v3"


def test_overrides_of_the_public_scale_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="non sovrascrivibili"):
        _config(
            tmp_path,
            {
                "version": 1,
                "regions": {
                    "it-liguria": {
                        "provenance": PROVENANCE,
                        "overrides": {"classes": {"moderate": [0.1, 0.2]}},
                    }
                },
            },
        )


def test_an_override_without_provenance_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        _config(
            tmp_path,
            {"version": 1, "regions": {"it-liguria": {"overrides": {"static": {}}}}},
        )


def test_an_override_that_breaks_the_schema_fails_at_build_time(tmp_path: Path) -> None:
    cfg = _config(
        tmp_path,
        {
            "version": 1,
            "regions": {
                "it-liguria": {
                    "provenance": PROVENANCE,
                    "overrides": {"static": {"non_esiste": 1.0}},
                }
            },
        },
    )
    with pytest.raises(ValidationError):
        RegionalLandslideEngine(load_regional_thresholds(), cfg)


# ---------------------------------------------------------------------------
# Smorzamento con l'affidabilità
# ---------------------------------------------------------------------------
def _liguria(tmp_path: Path, damping: float) -> RegionalLandslideEngine:
    cfg = _config(
        tmp_path,
        {
            "version": 1,
            "reliability": {"damping": damping},
            "regions": {
                "it-liguria": {
                    "provenance": PROVENANCE,
                    "overrides": {"static": {"slope_saturation_deg": 20.0}},
                }
            },
        },
    )
    return RegionalLandslideEngine(load_regional_thresholds(), cfg)


def test_full_damping_on_an_unmeasured_cell_returns_the_v1_score(tmp_path: Path) -> None:
    b = BUNDLES[1]  # nessuna pioggia: «non misurato»
    v1 = MultiFactorScoringEngine(load_regional_thresholds()).score(b)
    smorzato = _liguria(tmp_path, 1.0).score(b)
    assert not smorzato.breakdown.measured()
    assert smorzato.score == v1.score
    assert smorzato.level == v1.level


def test_damping_lies_between_v1_and_the_regional_score(tmp_path: Path) -> None:
    b = BUNDLES[0]
    v1 = MultiFactorScoringEngine(load_regional_thresholds()).score(b).score
    pieno = _liguria(tmp_path, 0.0).score(b).score
    smorzato = _liguria(tmp_path, 0.5).score(b).score
    assert min(v1, pieno) <= smorzato <= max(v1, pieno)


# ---------------------------------------------------------------------------
# Registry e resolver
# ---------------------------------------------------------------------------
def test_the_regional_challenger_is_registered_for_landslide() -> None:
    engine = resolve(HazardType.LANDSLIDE, ScoringEngineKind.REGIONAL)
    assert isinstance(engine, RegionalLandslideEngine)
    assert registered_breakdown(HazardType.LANDSLIDE, ScoringEngineKind.REGIONAL) is (
        ComponentBreakdown
    )
    assert not registry.is_registered(HazardType.FLOOD, ScoringEngineKind.REGIONAL)


def test_the_regional_engine_is_never_the_champion() -> None:
    s = Settings.model_validate({"scoring": {"engine": "regional"}})
    engine = resolve_scoring_engine(settings=s)
    assert type(engine) is MultiFactorScoringEngine


def test_the_regional_engine_runs_as_the_shadow_challenger() -> None:
    s = Settings.model_validate(
        {"scoring": {"mode": ScoringMode.SHADOW.value, "challenger": "regional"}}
    )
    assert type(resolve_scoring_engine(settings=s)) is MultiFactorScoringEngine
    assert isinstance(resolve_challenger(settings=s), RegionalLandslideEngine)


def test_a_failing_challenger_leaves_the_v1_champion_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def rotto(path: Path | str | None = None) -> RegionalConfig:
        raise FileNotFoundError("regional/landslide.yaml")

    monkeypatch.setattr(regional_mod, "load_regional_config", rotto)
    s = Settings.model_validate(
        {"scoring": {"mode": ScoringMode.SHADOW.value, "challenger": "regional"}}
    )
    assert resolve_challenger(settings=s) is None
    assert type(resolve_scoring_engine(settings=s)) is MultiFactorScoringEngine


def test_the_regional_challenger_for_another_hazard_is_none() -> None:
    s = Settings.model_validate(
        {"scoring": {"mode": ScoringMode.SHADOW.value, "challenger": "regional"}}
    )
    assert resolve_challenger(settings=s, hazard=HazardType.FLOOD) is None


def test_a_challenger_equal_to_the_champion_is_refused() -> None:
    s = Settings.model_validate(
        {"scoring": {"mode": ScoringMode.SHADOW.value, "challenger": "deterministic"}}
    )
    assert resolve_challenger(settings=s) is None


def test_an_empty_challenger_env_keeps_the_old_pairing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORING__CHALLENGER", "")
    monkeypatch.setenv("SCORING__ENGINE", "")
    monkeypatch.setenv("SCORING__MODE", "")
    s = Settings.model_validate({"scoring": {"engine": "ml", "mode": "shadow", "challenger": ""}})
    assert s.scoring.challenger is None
    assert type(resolve_challenger(settings=s)) is MultiFactorScoringEngine


# ---------------------------------------------------------------------------
# Affidabilità del dato: metadato, non punteggio
# ---------------------------------------------------------------------------
def _dato(stato: StatoDato) -> DatoDiBase:
    return DatoDiBase(
        id="pai",
        nome="PAI frane",
        colonna="pai_class_norm",
        stato=stato,
        valore=None,
        lettura="-",
        fonte="ISPRA",
        licenza="CC-BY 4.0",
    )


def test_reliability_is_metadata_and_leaves_the_v1_score_alone() -> None:
    v1 = MultiFactorScoringEngine(load_regional_thresholds())
    scored = v1.score(BUNDLES[0])
    prima = scored.model_dump_json()
    r = cell_reliability(scored.breakdown)
    assert r is not None and r.measured
    assert scored.model_dump_json() == prima


def test_unmeasured_rain_makes_the_cell_unmeasured_not_zero() -> None:
    scored = MultiFactorScoringEngine(load_regional_thresholds()).score(BUNDLES[1])
    r = cell_reliability(scored.breakdown)
    assert r is not None
    assert not r.measured and r.score is None
    assert reliability_weight(r) == 0.0


def test_a_source_not_loaded_lowers_the_reliability() -> None:
    scored = MultiFactorScoringEngine(load_regional_thresholds()).score(BUNDLES[0])
    piena = cell_reliability(scored.breakdown, dati=[_dato(StatoDato.PRESENTE)])
    mezza = cell_reliability(
        scored.breakdown, dati=[_dato(StatoDato.PRESENTE), _dato(StatoDato.NON_CARICATO)]
    )
    assert piena is not None and mezza is not None
    assert mezza.score is not None and piena.score is not None
    assert mezza.score <= 0.5
    assert mezza.score <= piena.score
    assert any("non caricato" in m for m in mezza.reasons)


def test_radar_coverage_counts_only_where_radar_rain_was_read() -> None:
    assert radar_coverage(0.4, None) is None
    parziale = Reliability.of(0.4, "il radar DPC vede la cella solo in parte")
    assert radar_coverage(0.4, 12.0) == parziale
    assert radar_coverage(1.0, 12.0) == Reliability.of(1.0)
    assert cell_reliability(None, radar=radar_coverage(0.4, 12.0)) == parziale


def test_radar_rain_outside_the_mosaic_is_unmeasured() -> None:
    assert radar_coverage(None, 12.0) == Reliability.not_measured("cella fuori dal mosaico radar")


@pytest.mark.parametrize("valore", [float("nan"), float("inf"), -0.1, 1.5])
def test_an_invalid_radar_score_degrades_instead_of_raising(valore: float) -> None:
    r = radar_coverage(valore, 12.0)
    assert r is not None and not r.measured


def test_nothing_to_go_on_is_none_not_trusted() -> None:
    assert cell_reliability(None) is None
    assert reliability_weight(None) == 0.0


def test_an_unreadable_factors_blob_is_unknown_not_good() -> None:
    """Senza il breakdown non si sa se l'innesco è arrivato: le sorgenti da
    sole direbbero «buono» anche su una cella non misurata."""
    r = reliability_from_factors(
        HazardType.LANDSLIDE,
        {"s": "rotto"},
        dati=[_dato(StatoDato.PRESENTE)],
        radar=Reliability.of(1.0),
    )
    assert r is None


def test_an_unreadable_blob_on_an_unmeasured_row_is_unmeasured() -> None:
    r = reliability_from_factors(
        HazardType.LANDSLIDE, {"s": "rotto"}, dati=[_dato(StatoDato.PRESENTE)], measured=False
    )
    assert r is not None and not r.measured and r.score is None


def test_the_row_measured_flag_wins_over_the_other_parts() -> None:
    scored = MultiFactorScoringEngine(load_regional_thresholds()).score(BUNDLES[0])
    assert scored.breakdown.measured()
    r = cell_reliability(scored.breakdown, dati=[_dato(StatoDato.PRESENTE)], measured=False)
    assert r is not None and not r.measured
    assert any("innesco non arrivato" in m for m in r.reasons)


def test_reliability_round_trips_through_factors() -> None:
    scored = MultiFactorScoringEngine(load_regional_thresholds()).score(BUNDLES[0])
    dal_blob = reliability_from_factors(HazardType.LANDSLIDE, scored.breakdown.factors_payload())
    assert dal_blob == cell_reliability(scored.breakdown)


def test_provenance_kinds_report_what_actually_runs() -> None:
    regionale = Settings.model_validate({"scoring": {"engine": "regional", "mode": "shadow"}})
    assert champion_kind(regionale) is ScoringEngineKind.DETERMINISTIC
    assert challenger_kind(regionale) is ScoringEngineKind.ML
    sfidante = Settings.model_validate({"scoring": {"mode": "shadow", "challenger": "regional"}})
    assert challenger_kind(sfidante) is ScoringEngineKind.REGIONAL
    assert challenger_kind(Settings.model_validate({"scoring": {}})) is None


def test_the_regional_backtest_report_does_not_overwrite_the_ml_one() -> None:
    from limen.cli.backtest import suffisso_report

    assert suffisso_report("V1") == ""
    assert suffisso_report("sfidante v7") == "_sfidante"
    assert suffisso_report("regional") == "_regional"


def test_a_broken_regional_yaml_fails_the_backtest_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from limen.cli import backtest

    letto: list[bool] = []

    def rotto(path: Path | str | None = None) -> RegionalConfig:
        letto.append(True)
        raise ValueError("regional/landslide.yaml non valido")

    monkeypatch.setattr(regional_mod, "load_regional_config", rotto)
    monkeypatch.setenv("LIMEN_BACKTEST_ENGINE", "regional")
    for k in ("LIMEN_BACKTEST_CHALLENGER", "LIMEN_BACKTEST_DURATE", "LIMEN_BACKTEST_CLIMA"):
        monkeypatch.setenv(k, "")
    assert asyncio.run(backtest.run()) == 1
    assert letto == [True]
