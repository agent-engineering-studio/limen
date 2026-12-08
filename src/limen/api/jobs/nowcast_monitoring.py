"""Radar-nowcast trigger — short-horizon event-driven monitoring.

Every ``NOWCAST__INTERVAL_MINUTES`` the job reads the latest DPC SRI
frame (national 1 km rain intensity, 5-minute refresh). AOIs where the
radar sees rain at/above ``NOWCAST__MIN_INTENSITY_MMH`` on at least
``NOWCAST__MIN_PIXELS`` km² get their monitoring workflow run
immediately instead of waiting for the hourly tick. Alerts flow through
the normal operational path (escalation, per-cell dedup, channels).
The trigger only decides *when* to run; what the flood engine reads from
the radar is the CUM accumulation of the ObservedRain step (#199), which
runs in every flood sweep, triggered or hourly.

A cooldown skips AOIs whose latest assessment is fresher than
``NOWCAST__COOLDOWN_MINUTES``, so radar triggers and the hourly job
never pile up on the same region.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from dpc_radar import DpcRadarError, correct

from limen.api.dependencies import AppDependencies
from limen.api.jobs._tracking import tracked
from limen.api.jobs.hourly_monitoring import comune_alerts_after_trigger, sweep_metrics
from limen.api.jobs.ids import JOB_NOWCAST_MONITORING
from limen.core.logging import get_logger
from limen.core.models.context import MonitoringContext
from limen.core.models.hazard import DEFAULT_HAZARD
from limen.data.db import acquire
from limen.data.repos import radar_temporali_repo
from limen.data.repos.aoi_repo import assessed_within
from limen.integrations.dpc.client import get_sri_series
from limen.integrations.dpc.temporali import temporali

log = get_logger(__name__)


#: Gli SRI dell'ultima mezz'ora per il moto: il più vecchio non oltre i 30
#: minuti e due vicini non oltre i 15 (dpc-radar ``MAX_BASELINE``/``MAX_STEP``).
_PASSO_MOTO = timedelta(minutes=15)
_FOTOGRAMMI_MOTO = 3


async def _salva_temporali(serie: list[Any], soglia_mmh: float) -> None:
    """I temporali di adesso per l'API (#643). Un errore qui non ferma la sveglia."""
    try:
        trovati = temporali(serie, soglia_mmh=soglia_mmh)
        await radar_temporali_repo.sostituisci(trovati)
    except Exception as exc:
        log.error("job.nowcast.temporali_error", error=str(exc), error_type=type(exc).__name__)
        return
    log.info("job.nowcast.temporali", n=len(trovati), observed_at=serie[-1].time.isoformat())


def _per_la_sveglia(sri: Any, *, correggi: bool) -> Any:
    """L'SRI che decide la sveglia: corretto con la mappa del bias se acceso (#643)."""
    if not correggi:
        return sri
    try:
        return correct(sri)
    except DpcRadarError as exc:
        log.warning("integration.degraded", source="dpc_bias", error=str(exc))
        return sri


async def _aoi_bboxes() -> list[tuple[str, tuple[float, float, float, float]]]:
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, ST_XMin(bbox) AS x0, ST_YMin(bbox) AS y0,
                   ST_XMax(bbox) AS x1, ST_YMax(bbox) AS y1
            FROM aoi ORDER BY id
            """
        )
    return [
        (str(r["id"]), (float(r["x0"]), float(r["y0"]), float(r["x1"]), float(r["y1"])))
        for r in rows
    ]


async def run_nowcast_monitoring(deps: AppDependencies) -> dict[str, float]:
    """Radar sweep; returns max mm/h per triggered AOI."""
    cfg = deps.settings.nowcast
    serie = await get_sri_series(_PASSO_MOTO, _FOTOGRAMMI_MOTO)
    if not serie:
        log.info("job.nowcast.skip", reason="sri unavailable (degraded)")
        return {}
    await _salva_temporali(serie, cfg.storm_mmh)
    sri = _per_la_sveglia(serie[-1], correggi=cfg.bias_correction)

    started = datetime.now(UTC)
    triggered: dict[str, float] = {}
    for aoi_id, bbox in await _aoi_bboxes():
        peak, hot_pixels = sri.peak(bbox, threshold=cfg.min_intensity_mmh)
        if peak < cfg.min_intensity_mmh or hot_pixels < cfg.min_pixels:
            continue
        if await assessed_within(aoi_id, minutes=cfg.cooldown_minutes):
            log.info("job.nowcast.cooldown", aoi_id=aoi_id, peak_mmh=round(peak, 1))
            continue
        log.info(
            "job.nowcast.triggered",
            aoi_id=aoi_id,
            peak_mmh=round(peak, 1),
            hot_pixels=hot_pixels,
            observed_at=sri.time.isoformat(),
        )
        try:
            # Profilo orario e non previsionale (#78): questo tick è
            # event-driven e breve, e con `LLM__MODELS__BRIEFING` su un modello
            # lento un briefing sincrono lo terrebbe aperto per decine di
            # minuti. La narrativa arriva dopo, da `briefing_enrichment`, che
            # legge anche le righe di questo job.
            workflow = deps.build_workflow(profile="hourly")
            ctx = MonitoringContext(
                aoi_id=aoi_id,
                valuation_time=datetime.now(UTC),
                enable_insitu=deps.settings.enable_insitu,
            )
            async with tracked(JOB_NOWCAST_MONITORING, scope=aoi_id) as metrics:
                result = await workflow.run(ctx)
                metrics.update(sweep_metrics(result, cells=len(result.context.cell_results)))
            triggered[aoi_id] = round(peak, 1)
            log.info(
                "job.nowcast.aoi.done",
                aoi_id=aoi_id,
                cells=len(result.context.cell_results),
                assessment_id=result.context.assessment_id,
            )
        except Exception as exc:  # never bring the scheduler down
            log.error(
                "job.nowcast.error",
                aoi_id=aoi_id,
                error=str(exc),
                error_type=type(exc).__name__,
            )
    if triggered:
        # Il workflow gira per il pericolo di default (`build_workflow`).
        await comune_alerts_after_trigger(deps, DEFAULT_HAZARD, started)
    log.info("job.nowcast.done", triggered=triggered)
    return triggered
