"""Build one :class:`CellFeatureBundle` per cell from a workflow context.

Pure function: takes the snapshots already collected in
:class:`MonitoringContext` and shapes them into the engine's input
DTOs. No I/O. The executor layer is responsible for filling the
context; this is the deterministic glue.

Rainfall is per-cell when the context carries a rainfall-node grid
(``rain_nodes`` + ``rainfall_by_node`` from MeteoFetch): each cell gets the
series of its nearest node. Without a grid — or for a cell with no centroid
or an empty node series — it falls back to the single AOI-centroid series,
preserving the degradation invariant.

The same assembler feeds the V2 ML engine (`Limen_Project_Document.md`
§3.15), which is why the function is decoupled from any concrete scorer.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from typing import Any

from limen.core.models.context import MonitoringContext
from limen.core.models.risk import (
    CellFeatureBundle,
    DynamicInputs,
    RainfallSample,
    RainfallSeries,
    StaticFactors,
)
from limen.core.scoring.regional_thresholds import (
    CumulataBlock,
    HazardThresholds,
    RegionalThresholds,
)
from limen.integrations.openmeteo.grid import nearest_node


def _to_series(samples_in: Iterable[Any]) -> RainfallSeries:
    """Coerce (Open-Meteo-derived) samples into a typed series.

    MeteoFetch stores either a typed WeatherSample (preferred) or an
    already-typed RainfallSample. Both expose ``timestamp`` +
    ``precipitation_mm``; we duck-type on those attributes so the assembler
    stays decoupled from Open-Meteo specifics.

    Un'ora con ``precipitation_mm`` ``None`` resta nella serie come ora non
    misurata (#857), invece di sparire: limen-core la tiene fuori dalla
    cumulata, dentro l'evento di Caine come limite inferiore, e una finestra
    senza ore misurate non chiude il cancello d'innesco. Con tutte le ore
    misurate la serie è la stessa di prima, campione per campione.
    """
    samples: list[RainfallSample] = []
    for s in samples_in:
        ts = getattr(s, "timestamp", None)
        if ts is None:
            continue
        precip = getattr(s, "precipitation_mm", None)
        samples.append(
            RainfallSample(timestamp=ts, precipitation_mm=None if precip is None else float(precip))
        )
    return RainfallSeries(samples=tuple(samples))


def trigger_cumulata(thresholds: HazardThresholds) -> CumulataBlock | None:
    """La cumulata d'innesco del pericolo, ``None`` se non ne ha.

    Solo le frane hanno una cumulata d'innesco (``cumulata`` in
    ``landslide.yaml``): per gli altri pericoli il bundle resta com'era.
    """
    if not isinstance(thresholds, RegionalThresholds):
        return None
    return thresholds.cumulata


def trigger_window_hours(cumulata: CumulataBlock, static: StaticFactors) -> int | None:
    """Le ore che la cumulata somma per questa cella, ``None`` se non la usa.

    Come il motore: senza ``pioggia_riferimento_mm`` la cella resta su Caine,
    e una durata lunga conta solo se la cella ha il riferimento di quella
    durata.
    """
    if static.pioggia_riferimento_mm is None:
        return None
    lunghe = [d for d in cumulata.durate_lunghe if d in static.pioggia_riferimento_lunghe_mm]
    return max([cumulata.window_hours, *lunghe])


def rain_not_read(bundle: CellFeatureBundle, trigger: CumulataBlock | None) -> bool:
    """Se uno sfidante deve saltare la cella: la pioggia d'innesco non è letta.

    È la stessa condizione per cui il campione dice «non misurato»
    (``segnali["pioggia"]`` falso): nessuna ora misurata nella serie, anche
    perché :func:`assemble_bundles` l'ha svuotata per un buco nella finestra
    d'innesco. Il motore ML non sa dirlo — leggerebbe la pioggia a zero e
    darebbe un punteggio da giornata asciutta — quindi lo sfidante non scrive
    la cella. Solo per i pericoli con una cumulata d'innesco.
    """
    return trigger is not None and not bundle.dynamic.rainfall.measured


def _gap_in_window(series: RainfallSeries, valuation_time: datetime, hours: int) -> bool:
    start = valuation_time - timedelta(hours=hours)
    return any(
        start < s.timestamp <= valuation_time and s.precipitation_mm is None for s in series.samples
    )


def _not_read(series: RainfallSeries) -> RainfallSeries:
    return RainfallSeries(
        samples=tuple(s.model_copy(update={"precipitation_mm": None}) for s in series.samples)
    )


def assemble_bundles(
    ctx: MonitoringContext,
    *,
    # None = la deduce il motore dall'AOI (#122); una stringa la impone.
    macroregion: str | None = None,
    trigger: CumulataBlock | None = None,
) -> Sequence[CellFeatureBundle]:
    """Return one :class:`CellFeatureBundle` per cell in the context.

    Missing snapshots degrade gracefully — they translate into ``None``
    fields on the bundle, and the deterministic engine treats those as
    neutral (0 for normalised factors, sigmoid midpoint for the
    soil/API sigmoids).

    ``trigger`` (da :func:`trigger_cumulata`) è la cumulata d'innesco; le ore
    che somma fino a ``valuation_time`` le dà :func:`trigger_window_hours`
    cella per cella. Un'ora non misurata lì dentro rende non letta
    tutta la pioggia della cella (#712): limen-core sommerebbe le sole ore
    presenti, e la coda oltre l'orizzonte del modello farebbe di una cumulata
    parziale un innesco basso che chiude il cancello, l'errore in direzione
    rassicurante. Così la cumulata è ``None``, il cancello non si applica e
    ``measured()`` dice «non misurato». Con tutte le ore presenti nella
    finestra il bundle è identico a prima.
    """
    fallback = _to_series(ctx.meteo_samples)
    nodes = [(float(lon), float(lat)) for lon, lat in ctx.rain_nodes]
    node_series = [_to_series(series) for series in ctx.rainfall_by_node]
    use_grid = bool(nodes) and len(node_series) == len(nodes)

    # The FWI chain lives on its own lattice (#62), so it gets its own
    # nearest-node lookup rather than reusing the rainfall one.
    fwi_nodes = [(float(lon), float(lat)) for lon, lat in ctx.fwi_nodes]
    use_fwi_grid = bool(fwi_nodes) and len(ctx.fwi_by_node) == len(fwi_nodes)

    # Same for the flood signals (#63): forecast rain and river discharge are
    # the flood engine's two triggers, so each cell reads the node nearest to
    # it rather than one number for the whole AOI.
    flood_nodes = [(float(lon), float(lat)) for lon, lat in ctx.flood_nodes]
    use_flood_grid = (
        bool(flood_nodes)
        and len(ctx.flood_rain_by_node) == len(flood_nodes)
        and len(ctx.flood_river_ratio_by_node) == len(flood_nodes)
    )

    # Le celle sono decine di migliaia e le serie poche (una per nodo): il
    # controllo e la serie svuotata si calcolano una volta per serie e finestra.
    gaps: dict[tuple[int, int], bool] = {}
    not_read: dict[int, RainfallSeries] = {}

    bundles: list[CellFeatureBundle] = []
    for cell_id in ctx.cell_ids:
        rainfall = fallback
        if use_grid:
            centroid = ctx.cell_centroids.get(cell_id)
            if centroid is not None:
                series = node_series[nearest_node(centroid[0], centroid[1], nodes)]
                # Un nodo senza alcuna ora misurata vale quanto un nodo che non
                # ha risposto: si ripiega sulla serie dell'AOI.
                if series.measured:
                    rainfall = series
        fire_weather = None
        fwi_tetto: float | None = None
        if use_fwi_grid:
            centroid = ctx.cell_centroids.get(cell_id)
            if centroid is not None:
                nodo = nearest_node(centroid[0], centroid[1], fwi_nodes)
                fire_weather = ctx.fwi_by_node[nodo]
                if len(ctx.fwi_tetto_by_node) == len(fwi_nodes):
                    fwi_tetto = ctx.fwi_tetto_by_node[nodo]

        flood_rain = ctx.flood_forecast_rain_72h_mm
        flood_river = ctx.river_discharge_ratio
        flood_quantili: tuple[float, ...] | None = None
        flood_head: float | None = None
        if use_flood_grid:
            centroid = ctx.cell_centroids.get(cell_id)
            if centroid is not None:
                i = nearest_node(centroid[0], centroid[1], flood_nodes)
                flood_rain = ctx.flood_rain_by_node[i]
                flood_river = ctx.flood_river_ratio_by_node[i]
                if len(ctx.flood_rain_quantiles_by_node) == len(flood_nodes):
                    flood_quantili = ctx.flood_rain_quantiles_by_node[i]
                if len(ctx.flood_rain_head_by_node) == len(flood_nodes):
                    flood_head = ctx.flood_rain_head_by_node[i]

        sf = ctx.static_by_cell.get(cell_id) or StaticFactors(cell_id=cell_id)
        hours = None if trigger is None else trigger_window_hours(trigger, sf)
        if hours is not None:
            key = (id(rainfall), hours)
            if key not in gaps:
                gaps[key] = _gap_in_window(rainfall, ctx.valuation_time, hours)
            if gaps[key]:
                if id(rainfall) not in not_read:
                    not_read[id(rainfall)] = _not_read(rainfall)
                rainfall = not_read[id(rainfall)]
        dyn = DynamicInputs(
            valuation_time=ctx.valuation_time,
            rainfall=rainfall,
            api_30_mm=ctx.api_30_mm,
            soil_moisture_0_7=ctx.soil_moisture_0_7,
            snow_depth_m=ctx.snow_depth_m,
            flood_forecast_rain_72h_mm=flood_rain,
            river_discharge_ratio=flood_river,
            flood_rain_quantiles=flood_quantili,
            flood_rain_observed_mm=ctx.flood_rain_observed_by_cell.get(cell_id),
            flood_rain_observed_years=ctx.flood_rain_observed_years_by_cell.get(cell_id),
            flood_rain_ahead_mm=ctx.flood_rain_ahead_by_cell.get(cell_id),
            flood_rain_head_mm=flood_head,
            coastal_surge_norm=ctx.coastal_surge_norm,
            seismic_history=ctx.seismic_per_cella.get(cell_id, ()),
            # Per cella (#146): la data dell'incendio che tocca **questa**
            # cella, non il più recente della regione.
            months_since_fire=fuoco[0] if (fuoco := ctx.fuoco_per_cella.get(cell_id)) else None,
            fire_severity=fuoco[1] if fuoco else None,
            fire_weather=fire_weather,
            fwi_normalisation_max=fwi_tetto,
            sensor_features=ctx.sensor_features_by_cell.get(cell_id),
        )
        bundles.append(
            CellFeatureBundle(
                aoi_id=ctx.aoi_id,
                cell_id=cell_id,
                static=sf,
                dynamic=dyn,
                macroregion=macroregion,
            )
        )
    return bundles
