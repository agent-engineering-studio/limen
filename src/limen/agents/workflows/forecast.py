"""Predictive (``now + H``) run of the scoring pipeline.

Shared by ``limen forecast`` (on-demand report) and the scheduled
forecast-monitoring job (event-driven predictive alerts). The trimmed
workflow stops at RiskScoring: no escalation, no LLM, no persistence —
callers decide what to do with the results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from limen.agents.executors import (
    AreaResolverExecutor,
    FireCheckExecutor,
    FwiUpdateExecutor,
    MeteoFetchExecutor,
    RiskScoringExecutor,
    SeismicCheckExecutor,
    StaticFactorsExecutor,
)
from limen.agents.workflow_runtime.builder import WorkflowBuilder
from limen.agents.workflows.main_workflow import _flood_signals_step
from limen.config.settings import Settings, get_settings
from limen.core.features.assembler import assemble_bundles, rain_not_read, trigger_cumulata
from limen.core.logging import get_logger
from limen.core.models.context import CellRiskRecord, MonitoringContext
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.core.models.risk import HazardBreakdown
from limen.core.scoring.base import ScoringEngine
from limen.core.scoring.regional_thresholds import load_hazard_thresholds
from limen.core.scoring.resolver import resolve_challenger, resolve_scoring_engine
from limen.core.scoring.senza_territorio import senza_territorio
from limen.data.caching.cached_openmeteo import CachedOpenMeteoClient

log = get_logger(__name__)


class ClampedApiClient(CachedOpenMeteoClient):
    """ERA5 archive lags ~5 days; a future ``as_of`` would silently drop the
    most recent — and most predictive — antecedent days. Clamp to today: the
    forecast rain itself is already in the hourly window."""

    async def get_api(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        as_of: date,
        days: int,
    ) -> dict[str, float]:
        today = datetime.now(UTC).date()
        return await super().get_api(aoi_id=aoi_id, bbox=bbox, as_of=min(as_of, today), days=days)


@dataclass(frozen=True, slots=True)
class ForecastRun:
    """Outcome of one predictive run over an AOI."""

    aoi_id: str
    horizon_h: int
    valuation_time: datetime
    cell_results: list[CellRiskRecord] = field(default_factory=list)
    ml_by_cell: dict[str, float] = field(default_factory=dict)

    @property
    def by_level(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.cell_results:
            out[c.level.value] = out.get(c.level.value, 0) + 1
        return out


def challenger_scores(
    ctx: MonitoringContext,
    challenger: ScoringEngine[HazardBreakdown],
    hazard: HazardType,
) -> dict[str, float]:
    """Il punteggio dello sfidante per cella, con la regola del campione.

    Stessa cumulata d'innesco del campione (#712): una cella che il campione
    dice «non misurato» resta fuori, invece di una probabilità calcolata
    sulla pioggia a zero.
    """
    if senza_territorio(hazard, ctx.static_by_cell):
        return {}
    trigger = trigger_cumulata(load_hazard_thresholds(hazard))
    return {
        bundle.cell_id: challenger.score(bundle).score
        for bundle in assemble_bundles(ctx, trigger=trigger)
        if not rain_not_read(bundle, trigger)
    }


async def run_forecast(
    *,
    aoi_id: str,
    horizon_h: int,
    cell_limit: int | None = None,
    settings: Settings | None = None,
    hazard: HazardType = DEFAULT_HAZARD,
) -> ForecastRun:
    """Score ``aoi_id`` at ``now + horizon_h`` with champion + ML challenger."""
    settings = settings or get_settings()
    champion = resolve_scoring_engine(settings=settings, hazard=hazard)
    challenger = resolve_challenger(settings=settings, hazard=hazard)

    builder = (
        WorkflowBuilder(f"limen-{hazard.value}-forecast")
        .add(AreaResolverExecutor(cell_limit=cell_limit))
        .add(StaticFactorsExecutor(hazard=hazard))
        .add(
            MeteoFetchExecutor(
                client=ClampedApiClient(),
                rain_node_deg=settings.meteo_rain_node_deg,
            )
        )
        .add(SeismicCheckExecutor())
        .add(FireCheckExecutor(min_hotspots=settings.firms.min_hotspots))
    )
    # Flood is a first-class output (#8): include the forecast flood signals so
    # the predictive H uplift is reflected in the forecast score too.
    # Come nello sweep orario: opzionale per le frane, obbligatorio per
    # l'alluvione — sono i suoi due trigger.
    if settings.enable_flood_forecast or hazard is HazardType.FLOOD:
        builder = builder.add(_flood_signals_step(hazard))
    # Senza questo passo la catena FWI non esisterebbe alla data prevista e
    # ogni cella incendio uscirebbe a zero: previsione sempre vuota, in
    # silenzio. Lo step cammina la catena fino al giorno chiesto e **non**
    # scrive i giorni futuri.
    if hazard is HazardType.WILDFIRE:
        builder = builder.add(FwiUpdateExecutor())
    wf = builder.add(RiskScoringExecutor(engine=champion, hazard=hazard)).build()

    valuation_time = datetime.now(UTC) + timedelta(hours=horizon_h)
    ctx = MonitoringContext(aoi_id=aoi_id, hazard_type=hazard, valuation_time=valuation_time)
    result = await wf.run(ctx)
    out = result.context

    ml_by_cell: dict[str, float] = {}
    if challenger is not None and out.cell_results:
        ml_by_cell = challenger_scores(out, challenger, hazard)

    return ForecastRun(
        aoi_id=aoi_id,
        horizon_h=horizon_h,
        valuation_time=valuation_time,
        cell_results=list(out.cell_results),
        ml_by_cell=ml_by_cell,
    )


__all__ = ["ClampedApiClient", "ForecastRun", "challenger_scores", "run_forecast"]
