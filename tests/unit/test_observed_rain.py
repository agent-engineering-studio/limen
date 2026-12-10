"""La pioggia già caduta nel ramo pluviale dell'alluvione (#199).

A Melito di Porto Salvo, la mattina del 10 ottobre 2026, la previsione a 72
ore dava 20 mm e il radar DPC ne aveva misurati 152 nelle 24 ore: il ramo
pluviale restava a zero mentre il paese si allagava.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Awaitable, Callable
from dataclasses import replace

import numpy as np
import rasterio
from dpc_radar import product
from rasterio.crs import CRS

from limen.agents.executors.observed_rain import ObservedRainExecutor
from limen.agents.executors.risk_scoring import alertable
from limen.core.features.assembler import assemble_bundles
from limen.core.models.context import CellRiskRecord, MonitoringContext
from limen.core.models.hazard import HazardType
from limen.core.models.risk import CellFeatureBundle, DynamicInputs, StaticFactors
from limen.core.scoring.flood import FloodScoringEngine
from limen.core.scoring.regional_thresholds import FloodThresholds, load_hazard_thresholds
from limen.integrations.dpc import RainGrid

_T = dt.datetime(2026, 10, 10, 6, tzinfo=dt.UTC)


def _engine() -> FloodScoringEngine:
    t = load_hazard_thresholds(HazardType.FLOOD)
    assert isinstance(t, FloodThresholds)
    return FloodScoringEngine(t)


def _soglia() -> float:
    t = load_hazard_thresholds(HazardType.FLOOD)
    assert isinstance(t, FloodThresholds)
    return t.pluvial.threshold_mm


def _bundle(
    *, prevista: float | None, osservata: float | None, resto: float | None
) -> CellFeatureBundle:
    return CellFeatureBundle(
        aoi_id="it-calabria",
        cell_id="melito",
        static=StaticFactors(cell_id="melito", flood_hazard_norm=0.8),
        dynamic=DynamicInputs(
            valuation_time=_T,
            flood_forecast_rain_72h_mm=prevista,
            flood_rain_observed_mm=osservata,
            flood_rain_head_mm=resto,
            soil_moisture_0_7=0.35,
        ),
    )


def test_melito_il_radar_porta_la_pioggia_che_la_previsione_non_vedeva() -> None:
    senza = _engine().score(_bundle(prevista=20.0, osservata=None, resto=None))
    con = _engine().score(_bundle(prevista=20.0, osservata=152.0, resto=8.0))
    assert senza.score == 0.0
    assert con.breakdown.rain_mm == 160.0
    assert con.breakdown.rain_observed_mm == 152.0
    assert con.score >= 0.45


def test_una_osservata_minore_non_abbassa_la_previsione() -> None:
    """La previsione di un temporale in arrivo resta: vale la maggiore."""
    r = _engine().score(_bundle(prevista=110.0, osservata=5.0, resto=30.0))
    assert r.breakdown.rain_mm == 110.0


def test_senza_previsione_resta_la_pioggia_misurata() -> None:
    """#199 con Open-Meteo giù: 90 mm già misurati dal radar non si perdono.
    Senza prevista né resto l'osservata è un limite inferiore (limen-core
    0.17.2): sopra la soglia pluviale la pioggia è misurata e la cella allerta."""
    soglia = _soglia()
    assert soglia <= 90.0
    r = _engine().score(_bundle(prevista=None, osservata=90.0, resto=None))
    assert r.breakdown.rain_mm == 90.0
    assert r.breakdown.rain_lower_bound is True
    assert r.breakdown.measured()
    assert r.breakdown.segnali()["pioggia"] is True
    assert r.score > 0.0
    record = CellRiskRecord(
        cell_id="melito",
        hazard_type=HazardType.FLOOD,
        score=r.score,
        level=r.level,
        breakdown=r.breakdown,
    )
    assert alertable(record)


def test_senza_previsione_un_osservata_sotto_soglia_non_e_misurata() -> None:
    """Sotto la soglia l'osservata da sola potrebbe solo rassicurare (#713):
    la pioggia è «non misurato», non `osservata + 0`, e la cella non allerta."""
    soglia = _soglia()
    r = _engine().score(_bundle(prevista=None, osservata=soglia * 0.5, resto=None))
    assert r.breakdown.rain_mm is None
    assert r.breakdown.rain_lower_bound is False
    assert not r.breakdown.measured()
    record = CellRiskRecord(
        cell_id="melito",
        hazard_type=HazardType.FLOOD,
        score=r.score,
        level=r.level,
        breakdown=r.breakdown,
    )
    assert not alertable(record)


def test_senza_previsione_sull_intera_finestra_il_resto_basta() -> None:
    r = _engine().score(_bundle(prevista=None, osservata=90.0, resto=4.0))
    assert r.breakdown.rain_mm == 94.0
    assert r.breakdown.measured()


def test_il_radar_arriva_alla_cella_e_la_previsione_restante_al_nodo() -> None:
    ctx = MonitoringContext(
        aoi_id="aoi",
        hazard_type=HazardType.FLOOD,
        valuation_time=_T,
        cell_ids=("a", "b"),
        cell_centroids={"a": (15.0, 41.0), "b": (15.01, 41.0)},
        flood_nodes=((15.0, 41.0),),
        flood_rain_by_node=(20.0,),
        flood_rain_head_by_node=(8.0,),
        flood_river_ratio_by_node=(None,),
        flood_rain_observed_by_cell={"a": 152.0},
    )
    dyn = {b.cell_id: b.dynamic for b in assemble_bundles(ctx)}
    assert (dyn["a"].flood_rain_observed_mm, dyn["a"].flood_rain_head_mm) == (152.0, 8.0)
    assert dyn["b"].flood_rain_observed_mm is None


def _frame(observed_at: dt.datetime) -> RainGrid:
    """Un nubifragio di pochi chilometri su terreno asciutto: deve passare (#643)."""
    data = np.full((10, 10), 3.0, dtype=np.float32)
    data[4:7, 4:7] = 150.0
    return RainGrid(
        product("CUM24"),
        observed_at,
        data.astype(np.float64),
        rasterio.Affine(0.1, 0, 15.0, 0, -0.1, 42.0),
        CRS.from_epsg(4326),
    )


def _ctx() -> MonitoringContext:
    return MonitoringContext(
        aoi_id="aoi",
        hazard_type=HazardType.FLOOD,
        valuation_time=_T,
        cell_ids=("nubifragio", "fuori", "senza-centroide"),
        cell_centroids={"nubifragio": (15.55, 41.45), "fuori": (30.0, 50.0)},
    )


async def _uguale(hours: int, at: dt.datetime) -> RainGrid:
    """Il fotogramma precedente identico: il controllo di #235 non scarta niente."""
    return _frame(at)


def _step(
    fetch: Callable[[int], Awaitable[RainGrid | None]],
    fetch_at: Callable[[int, dt.datetime], Awaitable[RainGrid | None]] = _uguale,
) -> ObservedRainExecutor:
    return ObservedRainExecutor(
        hours=24, max_age_minutes=90, max_step_mm=150.0, fetch=fetch, fetch_at=fetch_at
    )


async def test_lo_step_mette_la_cumulata_sulle_celle() -> None:
    async def _fetch(hours: int) -> RainGrid:
        assert hours == 24
        return _frame(_T - dt.timedelta(minutes=20))

    out = await _step(_fetch).run(_ctx())
    assert out.flood_rain_observed_by_cell == {"nubifragio": 150.0}


async def test_un_fotogramma_lontano_dall_istante_non_vale() -> None:
    """Un replay del 2024 non deve leggere la pioggia di stamattina."""

    async def _fetch(hours: int) -> RainGrid:
        return _frame(_T - dt.timedelta(hours=3))

    out = await _step(_fetch).run(_ctx())
    assert out.flood_rain_observed_by_cell == {}


async def test_senza_radar_lo_sweep_prosegue() -> None:
    async def _fetch(hours: int) -> None:
        return None

    out = await _step(_fetch).run(_ctx())
    assert out.flood_rain_observed_by_cell == {}


def _guasto(observed_at: dt.datetime) -> RainGrid:
    """La serie delle :30 del 9-11 ottobre 2026 (#235): una campana fasulla
    dove il fotogramma delle :00 leggeva 28 mm."""
    g = _frame(observed_at)
    data = g.data.copy()
    data[4:7, 4:7] = 925.0
    return replace(g, data=data)


def _con(observed_at: dt.datetime, mm: float) -> RainGrid:
    g = _frame(observed_at)
    data = g.data.copy()
    data[4:7, 4:7] = mm
    return replace(g, data=data)


async def test_un_fotogramma_guasto_lascia_il_posto_al_precedente() -> None:
    """#429: si scarta il fotogramma intero, non la cima della campana."""

    async def _fetch(hours: int) -> RainGrid:
        return _guasto(_T - dt.timedelta(minutes=20))

    async def _prima(hours: int, at: dt.datetime) -> RainGrid:
        return _con(at, 140.0)

    out = await _step(_fetch, _prima).run(_ctx())
    assert out.flood_rain_observed_by_cell == {"nubifragio": 140.0}


async def test_il_precedente_troppo_vecchio_non_sostituisce_il_guasto() -> None:
    async def _fetch(hours: int) -> RainGrid:
        return _guasto(_T - dt.timedelta(minutes=70))

    out = await _step(_fetch).run(_ctx())
    assert out.flood_rain_observed_by_cell == {}


async def test_il_fotogramma_pulito_dopo_quello_guasto_vale_intero() -> None:
    """#429: il salto è in discesa, quindi a sbagliare era il precedente."""

    async def _fetch(hours: int) -> RainGrid:
        return _frame(_T - dt.timedelta(minutes=20))

    async def _prima(hours: int, at: dt.datetime) -> RainGrid:
        return _guasto(at)

    out = await _step(_fetch, _prima).run(_ctx())
    assert out.flood_rain_observed_by_cell == {"nubifragio": 150.0}


async def test_un_nubifragio_vero_cresce_entro_il_tetto_e_passa() -> None:
    async def _prima(hours: int, at: dt.datetime) -> RainGrid:
        g = _frame(at)
        data = g.data.copy()
        data[4:7, 4:7] = 60.0
        return replace(g, data=data)

    async def _fetch(hours: int) -> RainGrid:
        return _frame(_T - dt.timedelta(minutes=20))

    out = await _step(_fetch, _prima).run(_ctx())
    assert out.flood_rain_observed_by_cell == {"nubifragio": 150.0}


async def test_senza_il_precedente_il_fotogramma_passa_com_e() -> None:
    async def _fetch(hours: int) -> RainGrid:
        return _frame(_T - dt.timedelta(minutes=20))

    async def _manca(hours: int, at: dt.datetime) -> None:
        return None

    out = await _step(_fetch, _manca).run(_ctx())
    assert out.flood_rain_observed_by_cell == {"nubifragio": 150.0}


async def test_il_precedente_chiesto_e_mezz_ora_prima() -> None:
    chiesti: list[dt.datetime] = []
    emesso = _T - dt.timedelta(minutes=20)

    async def _fetch(hours: int) -> RainGrid:
        return _frame(emesso)

    async def _prima(hours: int, at: dt.datetime) -> RainGrid:
        chiesti.append(at)
        return _frame(at)

    await _step(_fetch, _prima).run(_ctx())
    assert chiesti == [emesso - dt.timedelta(minutes=30)]


async def test_senza_il_precedente_i_valori_oltre_il_record_non_valgono() -> None:
    """#643: l'11/10/2026 alle 12:30 il CUM24 toccava 4597 mm. Senza il
    fotogramma prima il confronto non si fa, ma il record italiano delle 24 ore
    (948 mm) basta a dire che quei pixel non sono pioggia."""

    async def _fetch(hours: int) -> RainGrid:
        return _con(_T - dt.timedelta(minutes=20), 4597.0)

    async def _manca(hours: int, at: dt.datetime) -> None:
        return None

    out = await _step(_fetch, _manca).run(_ctx())
    assert out.flood_rain_observed_by_cell == {}


async def test_il_record_vale_anche_sul_precedente_che_sostituisce_il_guasto() -> None:
    async def _fetch(hours: int) -> RainGrid:
        return _con(_T - dt.timedelta(minutes=20), 9000.0)

    async def _prima(hours: int, at: dt.datetime) -> RainGrid:
        return _con(at, 2000.0)

    out = await _step(_fetch, _prima).run(_ctx())
    assert out.flood_rain_observed_by_cell == {}
