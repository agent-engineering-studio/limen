"""Scheduled predictive sweep — the event-driven forecast pipeline.

At ``FORECAST__HOURS_UTC`` (minute ``FORECAST__MINUTE``) the job re-scores each AOI at
``now + FORECAST__HORIZON_HOURS`` using forecast rain. When the champion
predicts cells at/above ``FORECAST__MIN_LEVEL``, a *predictive* alert is
dispatched through the same notification channels as operational alerts
(webhook → OpenClaw, Telegram, …) — clearly labelled as a forecast and
deduplicated per (AOI, horizon) in ``forecast_dispatches``, a ledger kept
separate from the operational per-cell dedup so the two paths can never
mask each other. Deterministic summary only: no LLM in the alert path.

With ``ALERT__LEVEL=comune`` this job dispatches nothing: the per-comune
forecast leaves from ``forecast_history`` right after it writes
``comune_alerts`` (#884), keyed on that run's own rows. Reading them from
here, at a different time and with a recomputed day, missed silently.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from limen.agents.executors.risk_scoring import alertable
from limen.agents.workflows.forecast import ForecastRun, run_forecast
from limen.api.dependencies import AppDependencies
from limen.core.logging import get_logger
from limen.core.models.context import AggregateAssessment, CellRiskRecord
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.core.models.risk import RiskLevel
from limen.core.scoring.resolver import HazardNotScorableError, check_scorable
from limen.data.repos.aoi_repo import list_aoi_ids
from limen.data.repos.forecast_dispatches_repo import dispatched_within, record_dispatch
from limen.notifications.base import (
    _HAZARD_LABEL_IT,
    AlertPayload,
    build_alert_payload,
    level_at_least,
)

log = get_logger(__name__)

_LEVEL_FROM_STRING = {lvl.value: lvl for lvl in RiskLevel}


def _forecast_summary_it(
    run: ForecastRun, triggered: list[CellRiskRecord], hazard: HazardType = DEFAULT_HAZARD
) -> str:
    """Deterministic Italian summary — only numbers from the forecast run."""
    counts = ", ".join(f"{lvl}: {n}" for lvl, n in sorted(run.by_level.items()))
    top = triggered[0]
    hazard_label = _HAZARD_LABEL_IT.get(hazard, hazard.value)
    return (
        f"PREVISIONE Limen rischio {hazard_label} a +{run.horizon_h} ore "
        f"(valida al {run.valuation_time:%d/%m %H:%M} UTC) per AOI {run.aoi_id}: "
        f"{len(triggered)} celle previste a livello {top.level.value} o superiore "
        f"(distribuzione {counts}). Cella di picco {top.cell_id} con punteggio "
        f"previsto {top.score:.2f}. Stima basata su pioggia prevista Open-Meteo; "
        f"il quadro operativo resta quello del monitoraggio orario."
    )


def build_forecast_payload(
    run: ForecastRun,
    triggered: list[CellRiskRecord],
    hazard: HazardType = DEFAULT_HAZARD,
) -> AlertPayload:
    """Assemble the predictive AlertPayload (deterministic, forecast-labelled)."""
    from limen.config.settings import get_settings

    pipeline_version = f"v1-forecast+{run.horizon_h}h"
    assessment = AggregateAssessment(
        aoi_id=run.aoi_id,
        hazard_type=hazard,
        horizon=f"{run.horizon_h}h",
        model_version=pipeline_version,
        pipeline_version=pipeline_version,
        valuation_time=run.valuation_time,
        n_cells=len(run.cell_results),
        cells_high_or_above=sum(
            1 for c in run.cell_results if alertable(c) and level_at_least(c.level, RiskLevel.High)
        ),
        cells_by_level=run.by_level,
        top_cells=triggered[:5],
    )
    payload = build_alert_payload(
        assessment=assessment,
        prioritised=[(c, c.score) for c in triggered],
        settings=get_settings().alert,
        dispatched_at=datetime.now(UTC),
    )
    return payload.model_copy(
        update={
            "summary_it": _forecast_summary_it(run, triggered, hazard),
            "pipeline_version": pipeline_version,
        }
    )


async def _enqueue_subscribers(
    deps: AppDependencies, fc: ForecastRun, triggered: list[CellRiskRecord], hazard: HazardType
) -> None:
    from limen.notifications import telegram_subscribers

    if not telegram_subscribers.active(deps.settings.notifications.telegram):
        return
    try:
        await telegram_subscribers.enqueue(
            [(c.cell_id, c.level) for c in triggered],
            hazard=hazard,
            aoi_id=fc.aoi_id,
            map_base_url=deps.settings.alert.map_base_url,
            window=timedelta(hours=deps.settings.forecast.dedup_window_hours),
            forecast=telegram_subscribers.Forecast(fc.horizon_h, fc.valuation_time),
        )
    except Exception as exc:  # gli iscritti non fermano le previsioni degli operatori
        log.warning(
            "job.forecast.subscribers.degraded",
            aoi_id=fc.aoi_id,
            error=str(exc)[:300],
            error_type=type(exc).__name__,
        )


async def run_forecast_monitoring(deps: AppDependencies) -> dict[str, int]:
    """Predictive sweep over every AOI; returns cells-triggered per AOI."""
    if deps.settings.alert.level == "comune":
        log.info("job.forecast.skip", reason="level=comune: parte da forecast_history")
        return {}
    cfg = deps.settings.forecast
    min_level = _LEVEL_FROM_STRING.get(cfg.min_level, RiskLevel.High)
    out: dict[str, int] = {}

    aoi_ids = await list_aoi_ids()
    # Checked once per hazard, not once per (hazard, AOI): an unscorable
    # hazard would otherwise raise for every AOI on every tick, filling the
    # log with the same fault.
    scorable: list[HazardType] = []
    for hazard in deps.settings.hazards.enabled:
        try:
            check_scorable(hazard)
        except HazardNotScorableError as exc:
            log.error("job.forecast.hazard_unavailable", hazard=hazard.value, error=str(exc))
            continue
        scorable.append(hazard)

    for hazard, aoi_id in ((h, a) for h in scorable for a in aoi_ids):
        try:
            fc = await run_forecast(
                aoi_id=aoi_id,
                horizon_h=cfg.horizon_hours,
                cell_limit=cfg.cell_limit,
                settings=deps.settings,
                hazard=hazard,
            )
            triggered = sorted(
                (c for c in fc.cell_results if alertable(c) and level_at_least(c.level, min_level)),
                key=lambda c: c.score,
                reverse=True,
            )
            # Summed across hazards: with a single one enabled this is the
            # same number this job has always returned.
            out[aoi_id] = out.get(aoi_id, 0) + len(triggered)
            if not triggered:
                continue
            # Gli iscritti che hanno chiesto le previsioni (#838), con la loro
            # dedup per chat e comune: prima di quella per AOI degli operatori.
            await _enqueue_subscribers(deps, fc, triggered, hazard)
            if await dispatched_within(
                aoi_id,
                horizon_h=cfg.horizon_hours,
                window=timedelta(hours=cfg.dedup_window_hours),
                hazard=hazard,
            ):
                log.info(
                    "job.forecast.deduped",
                    aoi_id=aoi_id,
                    hazard=hazard.value,
                    horizon_h=cfg.horizon_hours,
                )
                continue

            payload = build_forecast_payload(fc, triggered, hazard)
            outcomes = await deps.notification_dispatcher.dispatch(payload)
            if outcomes and not any(outcomes.values()):
                # Non registrata: la corsa dopo riprova invece di tacere per
                # tutta la finestra, come la previsione per comune.
                log.warning(
                    "job.forecast.all_channels_failed",
                    aoi_id=aoi_id,
                    hazard=hazard.value,
                    horizon_h=cfg.horizon_hours,
                    cells=len(triggered),
                    channels=outcomes,
                )
                continue
            await record_dispatch(
                aoi_id=aoi_id,
                horizon_h=cfg.horizon_hours,
                max_level=triggered[0].level.value,
                max_score=triggered[0].score,
                cells_alerted=len(triggered),
                channels=outcomes,
                summary=payload.summary_it,
                hazard=hazard,
            )
            log.info(
                "job.forecast.dispatched",
                aoi_id=aoi_id,
                hazard=hazard.value,
                horizon_h=cfg.horizon_hours,
                cells=len(triggered),
                channels=outcomes,
            )
        except Exception as exc:  # never bring the scheduler down
            log.error(
                "job.forecast.error",
                aoi_id=aoi_id,
                hazard=hazard.value,
                error=str(exc),
                error_type=type(exc).__name__,
            )
    log.info("job.forecast.done", per_aoi=out)
    return out
