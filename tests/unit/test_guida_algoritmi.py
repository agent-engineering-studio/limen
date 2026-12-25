"""La pagina «Gli algoritmi»: i segnaposto degli YAML e gli esempi calcolati.

Gli esempi della pagina si rifanno qui con i motori veri sugli stessi
ingressi: se un peso o una soglia cambia, il numero scritto nel testo non
torna più e il test lo dice.
"""

from __future__ import annotations

import importlib.util
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from fwi_chain import FwiParams, FwiState, advance

from limen.config.settings import ScoringSettings
from limen.core.cascades import load_cascades
from limen.core.cascades.attention import HazardStanding, attention_index
from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    CellFeatureBundle,
    DynamicInputs,
    FireWeatherState,
    RainfallSample,
    RainfallSeries,
    RiskLevel,
    StaticFactors,
)
from limen.core.scoring.engine import MultiFactorScoringEngine
from limen.core.scoring.flood.engine import FloodScoringEngine
from limen.core.scoring.regional_thresholds import (
    FloodThresholds,
    RegionalThresholds,
    WildfireThresholds,
    load_hazard_thresholds,
)
from limen.core.scoring.wildfire.engine import WildfireScoringEngine
from limen.data.repos.pai_repo import PAI_CLASS_TO_NORM

ROOT = Path(__file__).resolve().parents[2]
CONTENT = ROOT / "frontend" / "src" / "content"
FONTI = ROOT / "frontend" / "src" / "lib" / "fonti.ts"
IT, EN = "algoritmi.md", "algoritmi.en.md"
NOW = datetime(2026, 11, 20, 12, tzinfo=UTC)


def _generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_docs_bundle", ROOT / "scripts" / "build_docs_bundle.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GEN = _generator()


def _section(source: str, number: int) -> str:
    """La sezione `##` numero ``number`` (da 1), con i segnaposto risolti."""
    text: str = GEN._read(source)
    return re.split(r"^## ", text, flags=re.M)[number]


def _shows(number: int, *values: str) -> None:
    """Ogni valore, scritto all'inglese, compare nella sezione delle due lingue."""
    en, it = _section(EN, number), _section(IT, number)
    for value in values:
        shown = re.compile(rf"(?<![\d.,]){re.escape(value)}(?!\d|[.,]\d)")
        assert shown.search(en), f"{EN}, sezione {number}: manca {value}"
        shown = re.compile(rf"(?<![\d.,]){re.escape(value.replace('.', ','))}(?!\d|[.,]\d)")
        assert shown.search(it), f"{IT}, sezione {number}: manca {value}"


# --- segnaposto -------------------------------------------------------------


def test_parameter_is_written_in_the_language_of_the_page() -> None:
    text = "{{param:landslide.weights.static}} {{param:landslide.classes.low.1}}"
    assert GEN.resolve_parameters(text, IT) == "0,35 0,35"
    assert GEN.resolve_parameters(text, EN) == "0.35 0.35"
    assert GEN.resolve_parameters("{{param:alert_rule.flood.cutoff}}", IT) == "0,25"
    assert GEN.resolve_parameters("{{param:wildfire.fuel.by_clc_prefix.312}}", EN) == "1"


@pytest.mark.parametrize(
    "key",
    [
        "landslide.weights.inventato",
        "inventato.weights.static",
        "landslide.weights",
        "landslide.classes.low",
        "landslide.classes.low.2",
        "landslide",
        "../parameter_promotion.min_days_between_changes",
    ],
)
def test_unknown_or_non_scalar_key_stops_the_build(key: str) -> None:
    with pytest.raises(SystemExit) as error:
        GEN.resolve_parameters(f"{{{{param:{key}}}}}", IT)
    assert IT in str(error.value)
    assert key in str(error.value)


def test_malformed_placeholder_stops_the_build() -> None:
    with pytest.raises(SystemExit, match=re.escape(IT)):
        GEN.resolve_parameters("{{param:landslide.weights.static}", IT)


def test_no_placeholder_reaches_the_generated_files() -> None:
    for generated in CONTENT.glob("*.ts"):
        assert "{{param:" not in generated.read_text(encoding="utf-8"), generated.name


def test_both_languages_use_the_same_parameters_and_sources() -> None:
    it, en = ((GEN.GUIDA / source).read_text(encoding="utf-8") for source in (IT, EN))
    assert GEN.PARAM.findall(it), "la pagina non usa nessun parametro"
    assert sorted(GEN.PARAM.findall(it)) == sorted(GEN.PARAM.findall(en))
    links = re.compile(r"\]\(([^)\s]+)\)")
    assert sorted(links.findall(it)) == sorted(links.findall(en))
    known = set(re.findall(r'^    id: "([^"]+)"', FONTI.read_text(encoding="utf-8"), flags=re.M))
    used = set(re.findall(r"\(#/fonti/([^)\s]+)\)", it))
    assert used and used <= known


# --- esempi -----------------------------------------------------------------


def _bundle(static: StaticFactors, dynamic: DynamicInputs) -> CellFeatureBundle:
    return CellFeatureBundle(
        aoi_id="it-basilicata", cell_id=static.cell_id, static=static, dynamic=dynamic
    )


def _landslide(rain_mm: float) -> CellFeatureBundle:
    hours = range(23, -1, -1)
    return _bundle(
        StaticFactors(
            cell_id="esempio",
            iffi_density_500=4.0,
            slope_deg=27.0,
            pai_class_norm=PAI_CLASS_TO_NORM["P3"],
            litho_weight=0.85,
            pioggia_riferimento_mm=80.0,
        ),
        DynamicInputs(
            valuation_time=NOW,
            rainfall=RainfallSeries(
                samples=tuple(
                    RainfallSample(
                        timestamp=NOW - timedelta(hours=h), precipitation_mm=rain_mm / 24
                    )
                    for h in hours
                )
            ),
            api_30_mm=120.0,
            soil_moisture_0_7=0.38,
        ),
    )


def test_landslide_example_matches_the_engine() -> None:
    thresholds = load_hazard_thresholds(HazardType.LANDSLIDE)
    assert isinstance(thresholds, RegionalThresholds)
    engine = MultiFactorScoringEngine(thresholds)
    _shows(2, "4", "27", "0.85", "80", "120", "0.38", "60", "40")

    rainy = engine.score(_landslide(60.0))
    meteo = rainy.breakdown.meteo_terms
    event = meteo.evento_pioggia
    assert rainy.level is RiskLevel.Moderate
    assert event is not None and meteo.cumulata_norm is not None
    _shows(
        2,
        f"{rainy.breakdown.s:.4f}",
        f"{meteo.cumulata_norm:.2f}",
        f"{meteo.api_factor:.3f}",
        f"{meteo.soil_factor:.3f}",
        f"{rainy.breakdown.m:.3f}",
        f"{rainy.score:.3f}",
        f"{event.soglia_mm_h:.2f}",
        f"{meteo.caine_excess:.3f}",
    )

    gated = engine.score(_landslide(40.0))
    w = thresholds.weights
    before_gate = w.static * gated.breakdown.s + w.meteo * gated.breakdown.m
    assert gated.level is RiskLevel.Low
    assert before_gate > gated.score
    _shows(2, f"{gated.breakdown.m:.3f}", f"{before_gate:.3f}", f"{gated.score:.2f}")


def test_flood_example_matches_the_engine() -> None:
    thresholds = load_hazard_thresholds(HazardType.FLOOD)
    assert isinstance(thresholds, FloodThresholds)
    result = FloodScoringEngine(thresholds).score(
        _bundle(
            StaticFactors(
                cell_id="esempio",
                flood_hazard_norm=PAI_CLASS_TO_NORM["P3"],
                imperviousness_norm=0.2,
            ),
            DynamicInputs(
                valuation_time=NOW,
                flood_forecast_rain_72h_mm=90.0,
                soil_moisture_0_7=0.28,
                river_discharge_ratio=4.0,
            ),
        )
    )
    b = result.breakdown
    assert result.level is RiskLevel.High
    _shows(3, "90", "0.28", "0.2", "4", "0.8")
    _shows(3, f"{b.pluvial:.3f}", f"{b.fluvial:.3f}", f"{result.score:.3f}")


def test_wildfire_example_matches_the_chain_and_the_engine() -> None:
    thresholds = load_hazard_thresholds(HazardType.WILDFIRE)
    assert isinstance(thresholds, WildfireThresholds)
    fwi = thresholds.fwi
    day = advance(
        FwiState(ffmc=88.0, dmc=60.0, dc=400.0),
        month=8,
        temperature_c=31.0,
        relative_humidity_pct=35.0,
        wind_speed_kmh=15.0,
        rain_24h_mm=0.0,
        params=FwiParams(
            ffmc_start=fwi.ffmc_start,
            dmc_start=fwi.dmc_start,
            dc_start=fwi.dc_start,
            day_length_dmc=tuple(fwi.day_length_dmc),
            day_length_dc=tuple(fwi.day_length_dc),
        ),
    )
    result = WildfireScoringEngine(thresholds).score(
        _bundle(
            StaticFactors(cell_id="esempio", landuse_code="323", slope_deg=14.0),
            DynamicInputs(
                valuation_time=NOW,
                fire_weather=FireWeatherState(
                    day=date(2026, 8, 10),
                    ffmc=day.state.ffmc,
                    dmc=day.state.dmc,
                    dc=day.state.dc,
                    isi=day.isi,
                    bui=day.bui,
                    fwi=day.fwi,
                    chain_days=131,
                ),
            ),
        )
    )
    b = result.breakdown
    assert result.level is RiskLevel.High
    assert b.spinup is False
    _shows(4, "88", "60", "400", "31", "35", "15", "14")
    _shows(
        4,
        f"{day.state.ffmc:.1f}",
        f"{day.state.dmc:.1f}",
        f"{day.state.dc:.1f}",
        f"{day.isi:.1f}",
        f"{day.bui:.1f}",
        f"{day.fwi:.1f}",
        f"{b.fwi_norm:.3f}",
        f"{b.fuel:.1f}",
        f"{b.slope:.1f}",
        f"{result.score:.3f}",
    )


def test_attention_example_matches_the_function() -> None:
    exposure = 0.8
    landslide, wildfire = 0.51, 0.30
    index = attention_index(
        {
            "landslide": HazardStanding(landslide * (1 + exposure), RiskLevel.Moderate),
            "wildfire": HazardStanding(wildfire * (1 + exposure), RiskLevel.Moderate),
            "flood": HazardStanding(0.0, RiskLevel.None_, measured=False),
        },
        rule=load_cascades().attention,
    )
    assert index is not None
    _shows(5, "0.51", "0.30", "0.8", f"{landslide * (1 + exposure):.3f}", f"{index:.3f}")


def test_promotion_thresholds_are_the_ones_in_the_settings() -> None:
    fields = ScoringSettings.model_fields
    _shows(
        8,
        *(
            f"{fields[name].default:.2f}"
            for name in (
                "promotion_auc_pr_min",
                "promotion_brier_max",
                "promotion_hit_rate_min",
                "promotion_far_max",
            )
        ),
        f"{fields['promotion_lead_time_hours_min'].default:.0f}",
    )


# --- numeri di efficacia ----------------------------------------------------

MISURE = ROOT / "docs" / "misure"


def _figure(report: str, pattern: str) -> tuple[str, ...]:
    found = re.search(pattern, (MISURE / report).read_text(encoding="utf-8"))
    assert found, f"{report}: {pattern}"
    return found.groups()


def test_wildfire_figures_come_from_the_season_reports() -> None:
    burnt = hits = 0
    base = 0.0
    loads = []
    for region in ("basilicata", "calabria", "puglia", "sardegna", "sicilia"):
        report = f"backtest_wildfire_it-{region}_2025-06-01_2025-09-30.md"
        cells = int(_figure(report, r"Celle bruciate [^*]*\*\*(\d+)\*\*")[0])
        burnt += cells
        hits += int(_figure(report, r"Hit: \*\*(\d+)\*\*")[0])
        base += cells * float(_figure(report, r"Tasso di base\*\*: ([\d.]+)%")[0])
        loads.append(float(_figure(report, r"Carico per cella\*\*: ([\d.]+)%")[0]))
    found, rate = round(100 * hits / burnt), round(base / burnt)
    load = f"{round(min(loads))}", f"{round(max(loads))}"
    it, en = _section(IT, 9), _section(EN, 9)
    assert f"| {found} % ({hits:,} celle su {burnt:,}) | {rate} % |".replace(",", ".") in it
    assert f"| {found}% ({hits:,} cells out of {burnt:,}) | {rate}% |" in en
    assert f"dal {load[0]} al {load[1]} %" in it
    assert f"{load[0]} to {load[1]}%" in en


def test_landslide_figures_come_from_the_twelve_reports_and_the_audit() -> None:
    reports = sorted(p.name for p in MISURE.glob("backtest_it-*_relativa-cancello-0.6.md"))
    assert len(reports) == 12
    found = events = 0
    loads = []
    for report in reports:
        events += int(_figure(report, r"Comuni con un evento: \*\*(\d+)\*\*")[0])
        hit, load = _figure(
            report, r"entro 72 h\*\*: [\d.]+% \((\d+)\) con il ([\d.]+)% di comuni-giorno"
        )
        found += int(hit)
        loads.append(float(load))
    checked, anticipated = _figure(
        "limen90-audit.md", r"(\d+) verificati, \*\*(\d+) anticipati\*\*"
    )
    share = round(100 * found / events)
    load = f"{sum(loads) / len(loads):.1f}"
    it, en = (" ".join(_section(source, 9).split()) for source in (IT, EN))
    load_it = load.replace(".", ",")
    assert f"| {share} % | {load_it} % al giorno |" in it
    assert f"| {share}% | {load}% per day |" in en
    assert f"{found} comuni colpiti su {events} ({share} %)" in it
    assert f"{found} of {events} affected municipalities ({share}%)" in en
    assert f"ne ha anticipate {anticipated} su {checked}" in it
    assert f"anticipated {anticipated} out of {checked}" in en


def test_withdrawn_claims_do_not_come_back() -> None:
    it, en = (" ".join((GEN.GUIDA / source).read_text("utf-8").split()) for source in (IT, EN))
    assert "0,022" not in it and "volte meglio del caso" not in it
    assert "0.022" not in en and "times better than chance" not in en
