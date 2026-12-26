"""Motore alluvione e i suoi due trigger (issue #63).

Il pericolo che il progetto aveva già in casa: il mosaico idraulico ISPRA
alimentava il componente H del motore frane da tempo, e qui diventa la
suscettibilità di un pericolo suo.

Quel che si verifica è la forma della combinazione — massimo e non somma,
prodotto e non addizione — perché è lì che stanno le decisioni di progetto
che una "semplificazione" futura romperebbe in silenzio.
"""

from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from limen.config.settings import ScoringEngineKind
from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    CellFeatureBundle,
    DynamicInputs,
    FloodBreakdown,
    RiskLevel,
    StaticFactors,
)
from limen.core.scoring import registry
from limen.core.scoring.flood import FloodScoringEngine, fluvial_trigger, pluvial_trigger
from limen.core.scoring.regional_thresholds import (
    FloodThresholds,
    WaterWetnessBlock,
    load_hazard_thresholds,
)


def _thresholds() -> FloodThresholds:
    t = load_hazard_thresholds(HazardType.FLOOD)
    assert isinstance(t, FloodThresholds)
    return t


def _bundle(
    *,
    susceptibility: float | None = 0.8,
    rain_mm: float | None = None,
    discharge_ratio: float | None = None,
    soil: float | None = 0.35,
    imperviousness: float | None = None,
    slope: float | None = None,
    quota_sul_fondo: float | None = None,
    water_wetness: float | None = None,
) -> CellFeatureBundle:
    return CellFeatureBundle(
        aoi_id="aoi",
        cell_id="cell",
        static=StaticFactors(
            cell_id="cell",
            flood_hazard_norm=susceptibility,
            imperviousness_norm=imperviousness,
            slope_deg=slope,
            quota_sul_fondo_m=quota_sul_fondo,
            water_wetness_temp=water_wetness,
        ),
        dynamic=DynamicInputs(
            valuation_time=dt.datetime(2026, 11, 3, 12, tzinfo=dt.UTC),
            flood_forecast_rain_72h_mm=rain_mm,
            river_discharge_ratio=discharge_ratio,
            soil_moisture_0_7=soil,
        ),
    )


# ---------------------------------------------------------------------------
# Purezza
# ---------------------------------------------------------------------------
def test_scoring_the_same_bundle_twice_gives_the_same_answer() -> None:
    engine = FloodScoringEngine(_thresholds())
    b = _bundle(rain_mm=120.0)
    assert engine.score(b) == engine.score(b)


# ---------------------------------------------------------------------------
# La forma della combinazione
# ---------------------------------------------------------------------------
def test_the_two_triggers_combine_by_maximum_not_by_sum() -> None:
    """Una cella non è più allagata perché potrebbero accadere entrambi.

    Sono due modi diversi perché la stessa cella finisca sott'acqua; conta il
    peggiore, che è quello su cui un operatore deve pianificare. Sommarli
    lascerebbe che due segnali moderati ne inventino uno grave.
    """
    engine = FloodScoringEngine(_thresholds())
    only_rain = engine.score(_bundle(rain_mm=200.0)).score
    only_river = engine.score(_bundle(discharge_ratio=10.0)).score
    both = engine.score(_bundle(rain_mm=200.0, discharge_ratio=10.0)).score

    assert both == max(only_rain, only_river)
    assert both < only_rain + only_river


def test_susceptibility_multiplies_it_does_not_add() -> None:
    """L'acqua va in basso: un crinale non si allaga per quanto piova accanto.

    È la differenza con il motore incendio, dove un termine `base` tiene la
    roccia nuda sopra zero perché il fuoco ci arriva da fuori. Qui non esiste
    l'analogo, e sotto la soglia di terra asciutta il motore va a zero.
    """
    engine = FloodScoringEngine(_thresholds())
    t = _thresholds()

    ridge = engine.score(_bundle(susceptibility=0.0, rain_mm=300.0, discharge_ratio=50.0))
    assert ridge.score == 0.0
    assert ridge.level is RiskLevel.None_

    just_above_floor = engine.score(
        _bundle(susceptibility=t.susceptibility.floor + 0.01, rain_mm=300.0)
    )
    assert just_above_floor.score > 0.0


def test_an_unmapped_cell_is_not_a_safe_cell() -> None:
    """Il mosaico copre i bacini ufficialmente studiati.

    "Non studiato" non è "non allagabile": una cella fuori mappa prende un
    valore di ripiego basso — visibile ma incapace di arrivare in classe alta
    con la sola pioggia — e il breakdown dichiara che non è mappata.
    """
    engine = FloodScoringEngine(_thresholds())
    t = _thresholds()

    unmapped = engine.score(_bundle(susceptibility=None, rain_mm=300.0, discharge_ratio=50.0))
    assert unmapped.breakdown.mapped is False
    assert unmapped.score == pytest.approx(t.susceptibility.unmapped)
    assert unmapped.level is not RiskLevel.VeryHigh
    assert unmapped.score > 0.0


# ---------------------------------------------------------------------------
# Trigger pluviale
# ---------------------------------------------------------------------------
def test_rain_below_the_threshold_does_nothing() -> None:
    """La soglia intensità-durata è il punto sotto cui il drenaggio regge."""
    t = _thresholds()
    assert (
        pluvial_trigger(
            t.pluvial.threshold_mm - 1.0,
            soil_moisture=1.0,
            imperviousness=1.0,
            pluvial=t.pluvial,
            imperviousness_cfg=t.imperviousness,
        )
        == 0.0
    )


def test_dry_soil_damps_the_same_rain() -> None:
    """La prima pioggia se la beve il terreno; su suolo saturo scorre."""
    t = _thresholds()
    rain = 100.0
    dry = pluvial_trigger(
        rain,
        soil_moisture=0.0,
        imperviousness=None,
        pluvial=t.pluvial,
        imperviousness_cfg=t.imperviousness,
    )
    wet = pluvial_trigger(
        rain,
        soil_moisture=1.0,
        imperviousness=None,
        pluvial=t.pluvial,
        imperviousness_cfg=t.imperviousness,
    )
    assert 0.0 < dry < wet


def test_sealed_ground_multiplies_the_trigger_and_unknown_does_not_dampen_it() -> None:
    """0,4 di suolo sigillato vale 1,24; ignoto vale 1, non «più permeabile» (#1062)."""
    t = _thresholds()
    rain = (t.pluvial.threshold_mm + t.pluvial.saturation_mm) / 2

    def trigger(sealed: float | None, mm: float = rain) -> float:
        return pluvial_trigger(
            mm,
            soil_moisture=0.3,
            imperviousness=sealed,
            pluvial=t.pluvial,
            imperviousness_cfg=t.imperviousness,
        )

    bare = trigger(0.0)
    assert bare > 0.0 and trigger(1.0) < 1.0  # lontano dalla saturazione
    assert trigger(0.4) / bare == pytest.approx(1.24)
    assert trigger(1.0) / bare == pytest.approx(1.6)
    assert trigger(None) == bare
    assert trigger(1.0, 0.0) == 0.0


def test_unknown_soil_moisture_sits_between_dry_and_saturated() -> None:
    """Indovinare "asciutto" sopprimerebbe un'allerta vera, indovinare
    "bagnato" ne inventerebbe una.

    Saltare del tutto lo smorzamento è numericamente identico a "suolo
    saturo", cioè la lettura più allarmante: una risposta Open-Meteo degradata
    alzerebbe il trigger su un'intera AOI senza che nulla lo dicesse. Lo
    smorzamento per l'ignoto sta a metà fra i due estremi che la
    configurazione già definisce.
    """
    t = _thresholds()

    def trigger(soil: float | None) -> float:
        return pluvial_trigger(
            200.0,
            soil_moisture=soil,
            imperviousness=None,
            pluvial=t.pluvial,
            imperviousness_cfg=t.imperviousness,
        )

    dry = trigger(0.0)
    unknown = trigger(None)
    saturated = trigger(t.pluvial.wet_soil)

    assert dry < unknown < saturated
    assert unknown == pytest.approx((dry + saturated) / 2.0)


def test_sealed_ground_amplifies_only_the_pluvial_branch() -> None:
    """Il cemento non fa crescere un fiume.

    A parità di tutto, una cella impermeabilizzata prende un punteggio più
    alto se il trigger dominante è la pioggia, e identico se è il fiume.
    """
    engine = FloodScoringEngine(_thresholds())
    rain_sealed = engine.score(_bundle(rain_mm=90.0, imperviousness=0.9)).score
    rain_porous = engine.score(_bundle(rain_mm=90.0, imperviousness=0.0)).score
    assert rain_sealed > rain_porous

    river_sealed = engine.score(_bundle(discharge_ratio=10.0, imperviousness=0.9)).score
    river_porous = engine.score(_bundle(discharge_ratio=10.0, imperviousness=0.0)).score
    assert river_sealed == river_porous


def test_a_flat_town_off_the_river_map_takes_the_cloudburst() -> None:
    """Anzio, 9 ottobre 2026: 92 mm previsti, cella fuori dalla mappa ISPRA.

    La mappa dei fiumi non dice dove un nubifragio allaga una strada (#198):
    una cella costruita e piana deve prendere la pioggia anche se nessun fiume
    la mappa, mentre la stessa cella in campagna o in pendio resta com'era.
    """
    engine = FloodScoringEngine(_thresholds())
    citta = engine.score(_bundle(susceptibility=None, rain_mm=92.0, imperviousness=0.24, slope=3.4))
    campagna = engine.score(
        _bundle(susceptibility=None, rain_mm=92.0, imperviousness=0.0, slope=3.4)
    )
    pendio = engine.score(
        _bundle(susceptibility=None, rain_mm=92.0, imperviousness=0.24, slope=25.0)
    )
    assert citta.score > 0.25 > campagna.score
    # In pendio l'acqua scorre via: la suscettibilità della pioggia resta quella
    # della cella (il cemento continua ad amplificare il trigger, come prima).
    assert pendio.breakdown.pluvial_susceptibility == pendio.breakdown.susceptibility
    assert pendio.score < 0.25
    assert citta.breakdown.pluvial_susceptibility is not None
    assert citta.breakdown.pluvial_susceptibility > citta.breakdown.susceptibility
    assert citta.breakdown.factors_payload()["pluvial_susceptibility"] == (
        citta.breakdown.pluvial_susceptibility
    )


def test_where_the_river_map_exists_it_stays_the_authority() -> None:
    """Il termine città vale solo fuori mappa: una cella mappata in città ha la
    suscettibilità della mappa anche per la pioggia (#198)."""
    engine = FloodScoringEngine(_thresholds())
    mappata = engine.score(_bundle(susceptibility=0.4, rain_mm=92.0, imperviousness=0.5, slope=1.0))
    assert mappata.breakdown.pluvial_susceptibility == 0.4


def test_the_town_term_does_not_touch_the_river_branch() -> None:
    """Il cemento non fa crescere un fiume: a parità di portata, città e campagna
    fuori mappa hanno lo stesso punteggio fluviale."""
    engine = FloodScoringEngine(_thresholds())
    citta = engine.score(
        _bundle(susceptibility=None, discharge_ratio=10.0, imperviousness=0.5, slope=1.0)
    )
    campagna = engine.score(
        _bundle(susceptibility=None, discharge_ratio=10.0, imperviousness=0.0, slope=1.0)
    )
    assert citta.score == campagna.score


def test_without_the_block_the_pluvial_branch_uses_the_river_map() -> None:
    """Senza `pluvial_susceptibility` il motore è quello di prima della #198."""
    t = _thresholds().model_copy(update={"pluvial_susceptibility": None})
    engine = FloodScoringEngine(t)
    b = _bundle(susceptibility=None, rain_mm=92.0, imperviousness=0.24, slope=3.4)
    scored = engine.score(b)
    assert scored.breakdown.pluvial_susceptibility == scored.breakdown.susceptibility
    assert scored.score == pytest.approx(t.susceptibility.unmapped * scored.breakdown.pluvial)


# ---------------------------------------------------------------------------
# Quota sul fondo valle (#469)
# ---------------------------------------------------------------------------
def _con_terreno() -> FloodThresholds:
    from limen.core.scoring.regional_thresholds import TerrainBlock

    blocco = TerrainBlock(cut_m=52.0, class_step=0.2, min_norm=0.4, unmapped_above_m=172.0)
    return _thresholds().model_copy(update={"terrain": blocco})


def test_without_the_terrain_block_the_engine_is_unchanged() -> None:
    """Il blocco non è attivo in flood.yaml: la quota sul fondo non sposta nulla."""
    assert _thresholds().terrain is None
    engine = FloodScoringEngine(_thresholds())
    alta = engine.score(_bundle(rain_mm=120.0, quota_sul_fondo=300.0))
    bassa = engine.score(_bundle(rain_mm=120.0, quota_sul_fondo=2.0))
    assert alta.score == bassa.score
    assert alta.breakdown.susceptibility == 0.8


@pytest.mark.parametrize(
    ("quota", "attesa"),
    [(2.0, 0.8), (52.0, 0.8), (80.0, 0.6), (172.0, 0.6)],
)
def test_a_cell_high_above_the_valley_floor_drops_one_class(quota: float, attesa: float) -> None:
    """P3 sul fondo valle resta P3; sul versante scende a P2, non a zero."""
    engine = FloodScoringEngine(_con_terreno())
    scored = engine.score(_bundle(rain_mm=120.0, quota_sul_fondo=quota))
    assert scored.breakdown.susceptibility == pytest.approx(attesa)
    assert scored.breakdown.mapped


def test_never_below_the_lowest_mapped_class() -> None:
    engine = FloodScoringEngine(_con_terreno())
    scored = engine.score(_bundle(susceptibility=0.4, rain_mm=120.0, quota_sul_fondo=100.0))
    assert scored.breakdown.susceptibility == pytest.approx(0.4)


def test_far_above_the_floor_the_cell_weighs_as_unmapped_but_stays_mapped() -> None:
    """Pesa come una non mappata, ma il mosaico la mappa: il riquadro della cella
    non deve dire «fuori dalle zone mappate» di un poligono P3."""
    t = _con_terreno()
    scored = FloodScoringEngine(t).score(_bundle(rain_mm=120.0, quota_sul_fondo=400.0))
    assert scored.breakdown.mapped
    assert scored.breakdown.susceptibility == t.susceptibility.unmapped


def test_a_demoted_cell_does_not_take_the_town_boost() -> None:
    """La spinta urbana (#198) è tarata sulle celle fuori mosaico: una P3 alta,
    costruita e piana non deve finire sopra una P3 intermedia."""
    engine = FloodScoringEngine(_con_terreno())
    alta = engine.score(
        _bundle(rain_mm=120.0, quota_sul_fondo=400.0, imperviousness=0.9, slope=0.5)
    )
    intermedia = engine.score(
        _bundle(rain_mm=120.0, quota_sul_fondo=80.0, imperviousness=0.9, slope=0.5)
    )
    assert alta.breakdown.pluvial_susceptibility == alta.breakdown.susceptibility
    assert alta.score <= intermedia.score


def test_the_terrain_block_refuses_incoherent_settings() -> None:
    from pydantic import ValidationError

    from limen.core.scoring.regional_thresholds import TerrainBlock

    with pytest.raises(ValidationError):
        TerrainBlock(cut_m=52.0, class_step=0.2, min_norm=0.4, unmapped_above_m=40.0)
    sotto_il_floor = TerrainBlock(cut_m=52.0, class_step=0.2, min_norm=0.0)
    with pytest.raises(ValidationError):
        FloodThresholds.model_validate(
            {**_thresholds().model_dump(), "terrain": sotto_il_floor.model_dump()}
        )


def test_unknown_height_is_not_the_valley_floor_nor_the_ridge() -> None:
    """Senza DTM la quota è ignota: la classe resta quella del mosaico."""
    scored = FloodScoringEngine(_con_terreno()).score(_bundle(rain_mm=120.0, quota_sul_fondo=None))
    assert scored.breakdown.susceptibility == 0.8


# ---------------------------------------------------------------------------
# Acqua temporanea dentro la mappa (#420)
# ---------------------------------------------------------------------------
def _con_acqua() -> FloodThresholds:
    """Il blocco misurato l'8/11/2026, spento in flood.yaml (NO-GO)."""
    blocco = WaterWetnessBlock(full=0.15, min_factor=0.925, max_factor=1.25)
    return _thresholds().model_copy(update={"water_wetness": blocco})


def test_the_water_wetness_block_is_off_in_production() -> None:
    """#420 è NO-GO: il motore in produzione non legge l'acqua temporanea."""
    assert _thresholds().water_wetness is None
    engine = FloodScoringEngine(_thresholds())
    asciutta = engine.score(_bundle(susceptibility=0.6, discharge_ratio=10.0, water_wetness=0.0))
    golena = engine.score(_bundle(susceptibility=0.6, discharge_ratio=10.0, water_wetness=0.5))
    assert asciutta.score == golena.score


def test_temporary_water_reorders_cells_of_the_same_class() -> None:
    """Fra due celle P2 quella dove l'acqua si è vista sale, l'altra scende."""
    t = _con_acqua()
    ww = t.water_wetness
    assert ww is not None
    engine = FloodScoringEngine(t)
    asciutta = engine.score(_bundle(susceptibility=0.6, discharge_ratio=10.0, water_wetness=0.0))
    golena = engine.score(_bundle(susceptibility=0.6, discharge_ratio=10.0, water_wetness=0.5))
    assert asciutta.breakdown.susceptibility == pytest.approx(0.6 * ww.min_factor)
    assert golena.breakdown.susceptibility == pytest.approx(0.6 * ww.max_factor)
    assert golena.score > asciutta.score


def test_the_factor_is_linear_up_to_full() -> None:
    t = _thresholds().model_copy(
        update={"water_wetness": WaterWetnessBlock(full=0.2, min_factor=0.5, max_factor=1.5)}
    )
    engine = FloodScoringEngine(t)
    scored = engine.score(_bundle(susceptibility=0.4, water_wetness=0.1))
    assert scored.breakdown.susceptibility == pytest.approx(0.4 * 1.0)


def test_the_modulated_susceptibility_is_capped_at_one() -> None:
    engine = FloodScoringEngine(_con_acqua())
    scored = engine.score(_bundle(susceptibility=0.95, water_wetness=1.0))
    assert scored.breakdown.susceptibility == 1.0


def test_temporary_water_does_not_touch_unmapped_cells() -> None:
    """Fuori mappa EMS ha visto 31 celle allagate: il termine non si applica."""
    engine = FloodScoringEngine(_con_acqua())
    con = engine.score(_bundle(susceptibility=None, rain_mm=92.0, water_wetness=0.5))
    senza = engine.score(_bundle(susceptibility=None, rain_mm=92.0))
    assert con == senza


def test_unknown_temporary_water_leaves_the_class_alone() -> None:
    """NULL è «ignoto», non «mai vista acqua»: niente `min_factor`."""
    engine = FloodScoringEngine(_con_acqua())
    scored = engine.score(_bundle(susceptibility=0.6, water_wetness=None))
    assert scored.breakdown.susceptibility == 0.6


def test_without_the_block_the_class_is_the_susceptibility() -> None:
    t = _thresholds().model_copy(update={"water_wetness": None})
    scored = FloodScoringEngine(t).score(_bundle(susceptibility=0.6, water_wetness=0.5))
    assert scored.breakdown.susceptibility == 0.6


@pytest.mark.parametrize(
    ("full", "min_factor", "max_factor"),
    [(0.0, 0.9, 1.2), (0.15, 0.0, 1.2), (0.15, 1.1, 1.2), (0.15, 0.9, 0.95)],
)
def test_a_nonsense_water_wetness_block_is_refused(
    full: float, min_factor: float, max_factor: float
) -> None:
    with pytest.raises(ValidationError):
        WaterWetnessBlock(full=full, min_factor=min_factor, max_factor=max_factor)


# ---------------------------------------------------------------------------
# Trigger fluviale
# ---------------------------------------------------------------------------
def test_a_river_at_its_normal_flow_does_not_trigger() -> None:
    t = _thresholds()
    assert fluvial_trigger(t.fluvial.normal_ratio, fluvial=t.fluvial) == 0.0
    assert fluvial_trigger(None, fluvial=t.fluvial) == 0.0
    assert fluvial_trigger(t.fluvial.saturation_ratio, fluvial=t.fluvial) == 1.0


def test_the_breakdown_keeps_the_raw_signals() -> None:
    """Un operatore che contesta un punteggio deve poter risalire ai numeri
    grezzi, non solo ai due trigger normalizzati."""
    engine = FloodScoringEngine(_thresholds())
    b = engine.score(_bundle(rain_mm=88.0, discharge_ratio=3.2)).breakdown
    assert b.rain_mm == 88.0
    assert b.discharge_ratio == 3.2


# ---------------------------------------------------------------------------
# Registry e configurazione
# ---------------------------------------------------------------------------
def test_flood_is_registered_with_its_own_breakdown() -> None:
    assert registry.is_registered(HazardType.FLOOD, ScoringEngineKind.DETERMINISTIC)
    assert (
        registry.registered_breakdown(HazardType.FLOOD, ScoringEngineKind.DETERMINISTIC)
        is FloodBreakdown
    )
    engine = registry.resolve(HazardType.FLOOD, ScoringEngineKind.DETERMINISTIC)
    assert isinstance(engine, FloodScoringEngine)


def test_the_registry_refuses_the_wrong_hazard_configuration() -> None:
    landslide = load_hazard_thresholds(HazardType.LANDSLIDE)
    with pytest.raises(TypeError, match="flood engine needs FloodThresholds"):
        registry.resolve(HazardType.FLOOD, ScoringEngineKind.DETERMINISTIC, thresholds=landslide)


def test_a_saturation_below_its_threshold_is_refused() -> None:
    """Invertirle darebbe una rampa a pendenza negativa: più pioggia, meno
    rischio, senza che nulla lo segnali."""
    base = load_hazard_thresholds(HazardType.FLOOD).model_dump()
    with pytest.raises(ValueError, match="must exceed"):
        FloodThresholds.model_validate(
            {**base, "pluvial": {**base["pluvial"], "saturation_mm": 10.0}}
        )
    with pytest.raises(ValueError, match="must exceed"):
        FloodThresholds.model_validate(
            {**base, "fluvial": {"normal_ratio": 4.0, "saturation_ratio": 2.0}}
        )


def test_every_enum_hazard_now_has_a_schema_and_an_engine() -> None:
    """Il criterio di #57 messo alla prova per la terza volta: aggiungere un
    pericolo è uno YAML più una registrazione."""
    from limen.core.scoring.regional_thresholds import SCHEMA_BY_HAZARD
    from limen.core.scoring.resolver import check_scorable

    for hazard in HazardType:
        assert hazard in SCHEMA_BY_HAZARD, hazard
        check_scorable(hazard)


# ---------------------------------------------------------------------------
# I segnali arrivano per nodo, non uno per AOI
# ---------------------------------------------------------------------------
def test_each_cell_reads_the_signals_of_its_nearest_node() -> None:
    """Un numero solo copiato su ogni cella di una regione è l'errore che
    questo repo documenta già per la pioggia: 13 mm al centroide della Puglia
    contro 77 mm sulle celle che avevano davvero ceduto.

    Per l'alluvione è peggio, perché i due segnali *sono* il motore: un bacino
    in piena spingerebbe oltre la soglia di allerta celle di un bacino
    diverso.
    """
    from limen.core.features.assembler import assemble_bundles
    from limen.core.models.context import MonitoringContext

    ctx = MonitoringContext(
        aoi_id="aoi",
        hazard_type=HazardType.FLOOD,
        valuation_time=dt.datetime(2026, 11, 3, 12, tzinfo=dt.UTC),
        cell_ids=("ovest", "est"),
        cell_centroids={"ovest": (15.0, 41.0), "est": (17.0, 41.0)},
        # Il nodo ovest è in piena, quello est asciutto.
        flood_nodes=((15.0, 41.0), (17.0, 41.0)),
        flood_rain_by_node=(300.0, 0.0),
        flood_river_ratio_by_node=(9.0, None),
        # Gli scalari di AOI restano quelli storici e non devono vincere.
        flood_forecast_rain_72h_mm=0.0,
        river_discharge_ratio=1.0,
    )
    by_cell = {b.cell_id: b.dynamic for b in assemble_bundles(ctx)}

    assert by_cell["ovest"].flood_forecast_rain_72h_mm == 300.0
    assert by_cell["ovest"].river_discharge_ratio == 9.0
    assert by_cell["est"].flood_forecast_rain_72h_mm == 0.0
    # Nessun fiume su quel nodo: `None`, non il rapporto del vicino.
    assert by_cell["est"].river_discharge_ratio is None


def test_without_the_grid_the_cells_fall_back_to_the_aoi_scalars() -> None:
    """Il workflow frane non popola la griglia: lì i due segnali restano il
    bonus opzionale al componente H che sono sempre stati, e i punteggi del
    campione V1 non si muovono."""
    from limen.core.features.assembler import assemble_bundles
    from limen.core.models.context import MonitoringContext

    ctx = MonitoringContext(
        aoi_id="aoi",
        valuation_time=dt.datetime(2026, 11, 3, 12, tzinfo=dt.UTC),
        cell_ids=("c",),
        cell_centroids={"c": (15.0, 41.0)},
        flood_forecast_rain_72h_mm=42.0,
        river_discharge_ratio=1.7,
    )
    dyn = assemble_bundles(ctx)[0].dynamic
    assert dyn.flood_forecast_rain_72h_mm == 42.0
    assert dyn.river_discharge_ratio == 1.7


def test_the_configured_rain_window_is_the_one_fetched() -> None:
    """La soglia dichiara una finestra; lo step va a prendere quella.

    Confrontare 72 h di accumulo con una soglia calibrata su 24 h farebbe
    scattare il trigger su un autunno normale — e `window_hours` sarebbe
    configurazione validata, pubblicata nella scheda del modello, e mai letta.
    """
    from limen.agents.workflows.main_workflow import _flood_signals_step

    step = _flood_signals_step(HazardType.FLOOD)
    assert step._horizon_hours == _thresholds().pluvial.window_hours
    assert step._per_node is True

    # Per le frane resta il default storico.
    landslide = _flood_signals_step(HazardType.LANDSLIDE)
    assert landslide._per_node is False


# ---------------------------------------------------------------------------
# Cascata incendio → alluvione (#58)
# ---------------------------------------------------------------------------
def test_a_burnt_cell_takes_the_same_rain_worse() -> None:
    """Il differenziatore multi-rischio, in un numero.

    Un suolo percorso dal fuoco è idrofobico: la stessa pioggia scorre invece
    di infiltrarsi. Misurato con la configurazione di default: una cella P3
    con 75 mm previsti passa da Moderate a High se ha bruciato al mese di
    picco.

    75 mm e non 140: con le soglie ritarate sul truth set (40-120 mm/72 h,
    #64) 140 mm satura già la rampa pluviale, e un trigger a 1,0 non lascia
    spazio a nessun moltiplicatore. L'invariante è la stessa — la cascata
    sposta di una classe — ma per vederla serve un valore nell'interno della
    rampa, non oltre il suo tetto.
    """
    engine = FloodScoringEngine(_thresholds())

    def score(mesi: float | None) -> tuple[float, RiskLevel, float]:
        b = CellFeatureBundle(
            aoi_id="aoi",
            cell_id="cell",
            static=StaticFactors(cell_id="cell", flood_hazard_norm=0.8),
            dynamic=DynamicInputs(
                valuation_time=dt.datetime(2026, 11, 3, 12, tzinfo=dt.UTC),
                flood_forecast_rain_72h_mm=75.0,
                soil_moisture_0_7=0.35,
                months_since_fire=mesi,
            ),
        )
        r = engine.score(b)
        return r.score, r.level, r.breakdown.post_fire_multiplier

    intatta, livello_intatta, molt_intatta = score(None)
    bruciata, livello_bruciata, molt_bruciata = score(4.0)
    vecchia, _, molt_vecchia = score(24.0)

    assert molt_intatta == 1.0
    assert molt_bruciata > 1.0
    assert bruciata > intatta
    assert livello_bruciata is RiskLevel.High
    assert livello_intatta is RiskLevel.Moderate
    # Finestra chiusa: la vegetazione è ricresciuta, l'effetto è finito.
    assert molt_vecchia == 1.0
    assert vecchia == intatta


def test_the_cascade_touches_only_the_pluvial_branch() -> None:
    """Un incendio a valle non fa crescere un fiume a monte.

    A parità di tutto, una cella bruciata il cui trigger dominante è il fiume
    prende lo stesso punteggio di una intatta.
    """
    engine = FloodScoringEngine(_thresholds())

    def score(mesi: float | None) -> float:
        b = CellFeatureBundle(
            aoi_id="aoi",
            cell_id="cell",
            static=StaticFactors(cell_id="cell", flood_hazard_norm=0.8),
            dynamic=DynamicInputs(
                valuation_time=dt.datetime(2026, 11, 3, 12, tzinfo=dt.UTC),
                river_discharge_ratio=10.0,
                months_since_fire=mesi,
            ),
        )
        return engine.score(b).score

    assert score(4.0) == score(None)


def test_the_breakdown_says_why_the_score_is_higher() -> None:
    """Il moltiplicatore sta nel breakdown, non solo dentro il punteggio.

    Un operatore che vede un rischio pluviale più alto del previsto deve poter
    risalire al fatto che quella cella ha bruciato, e a quanti mesi fa —
    altrimenti la cascata è una correzione invisibile.
    """
    engine = FloodScoringEngine(_thresholds())
    b = CellFeatureBundle(
        aoi_id="aoi",
        cell_id="cell",
        static=StaticFactors(cell_id="cell", flood_hazard_norm=0.8),
        dynamic=DynamicInputs(
            valuation_time=dt.datetime(2026, 11, 3, 12, tzinfo=dt.UTC),
            flood_forecast_rain_72h_mm=140.0,
            months_since_fire=4.0,
        ),
    )
    bd = engine.score(b).breakdown
    assert bd.months_since_fire == 4.0
    assert bd.post_fire_multiplier > 1.0

    # E sopravvive al giro attraverso JSONB, come il resto del breakdown.
    import json

    from limen.core.models.risk import breakdown_from_factors

    assert (
        breakdown_from_factors(HazardType.FLOOD, json.loads(json.dumps(bd.factors_payload()))) == bd
    )
