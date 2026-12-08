"""Scheduled predictive sweep — the event-driven forecast pipeline.

At ``FORECAST__HOURS_UTC`` (minute ``FORECAST__MINUTE``) the job re-scores each AOI at
``now + FORECAST__HORIZON_HOURS`` using forecast rain. When the champion
predicts cells at/above ``FORECAST__MIN_LEVEL``, a *predictive* alert is
dispatched through the same notification channels as operational alerts
(webhook → OpenClaw, Telegram, …) — clearly labelled as a forecast and
deduplicated per (AOI, horizon) in ``forecast_dispatches``, a ledger kept
separate from the operational per-cell dedup so the two paths can never
mask each other. Deterministic summary only: no LLM in the alert path.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from limen.agents.workflows.forecast import ForecastRun, run_forecast
from limen.api.dependencies import AppDependencies
from limen.core.logging import get_logger
from limen.core.models.context import AggregateAssessment, CellRiskRecord
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.core.models.risk import RiskLevel
from limen.core.scoring.resolver import HazardNotScorableError, check_scorable
from limen.data.repos import comune_alerts_repo
from limen.data.repos.aoi_repo import list_aoi_ids
from limen.data.repos.forecast_dispatches_repo import dispatched_within, record_dispatch
from limen.notifications.base import (
    _HAZARD_LABEL_IT,
    AlertPayload,
    build_alert_payload,
    level_at_least,
)
from limen.notifications.comune_payload import build_comune_payload, forecast_summary_it, level_of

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
            1 for c in run.cell_results if level_at_least(c.level, RiskLevel.High)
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


async def _comune_forecast(deps: AppDependencies, fc: ForecastRun, hazard: HazardType) -> int:
    """La previsione pubblica per comune (#884): legge `comune_alerts`, non le celle.

    Solo i comuni con `alert` vero a quell'orizzonte; «non misurato» non parte.
    La dedup è quella delle previsioni, per AOI e orizzonte, come per cella.

    Ordine: `forecast_history` (alle :20) scrive `comune_alerts` per +24/+48/+72;
    questo job (alle :50) la legge. Si legge solo il giorno di destinazione di
    **questa** corsa, `valuation_time` (già ora + H) in ora italiana, e solo righe
    scritte da meno di un ciclo (`forecast.interval_hours`): una corsa saltata
    non si ripresenta come l'ultima, e mancando le righe non si spedisce.
    """
    from limen.notifications import telegram_subscribers

    cfg = deps.settings.forecast
    target_day = fc.valuation_time.astimezone(comune_alerts_repo.ROME).date()
    _, rows = await comune_alerts_repo.fetch_alerts(
        hazard,
        fc.horizon_h,
        aoi_id=fc.aoi_id,
        only_alerting=True,
        day=target_day,
        computed_after=datetime.now(UTC) - timedelta(hours=cfg.interval_hours),
    )
    rows = [r for r in rows if r.alert is True and r.value is not None]
    if not rows:
        return 0
    if telegram_subscribers.active(deps.settings.notifications.telegram):
        try:
            await telegram_subscribers.enqueue_comuni(
                [
                    telegram_subscribers.ComuneAlert(
                        r.istat_code,
                        r.name,
                        (lv := level_of(r.value or 0.0, hazard).value),
                        {lv: 1},
                    )
                    for r in rows
                ],
                hazard=hazard,
                aoi_id=fc.aoi_id,
                map_base_url=deps.settings.alert.map_base_url,
                window=timedelta(hours=cfg.dedup_window_hours),
                forecast=telegram_subscribers.Forecast(fc.horizon_h, fc.valuation_time),
            )
        except Exception as exc:
            log.warning(
                "job.forecast.subscribers.degraded",
                aoi_id=fc.aoi_id,
                error=str(exc)[:300],
                error_type=type(exc).__name__,
            )
    if await dispatched_within(
        fc.aoi_id,
        horizon_h=fc.horizon_h,
        window=timedelta(hours=cfg.dedup_window_hours),
        hazard=hazard,
    ):
        log.info("job.forecast.deduped", aoi_id=fc.aoi_id, hazard=hazard.value)
        return len(rows)
    pipeline_version = f"v1-forecast+{fc.horizon_h}h"
    payload = build_comune_payload(
        hazard=hazard,
        aoi_id=fc.aoi_id,
        rows=rows,
        settings=deps.settings.alert,
        dispatched_at=datetime.now(UTC),
        pipeline_version=pipeline_version,
    ).model_copy(
        update={
            "summary_it": forecast_summary_it(
                hazard, fc.aoi_id, fc.horizon_h, fc.valuation_time, rows
            )
        }
    )
    outcomes = await deps.notification_dispatcher.dispatch(payload)
    top = payload.aggregates[0]
    await record_dispatch(
        aoi_id=fc.aoi_id,
        horizon_h=fc.horizon_h,
        max_level=top.max_level.value,
        max_score=top.max_score,
        cells_alerted=0,
        channels=outcomes,
        summary=payload.summary_it,
        hazard=hazard,
    )
    return len(rows)


async def run_forecast_monitoring(deps: AppDependencies) -> dict[str, int]:
    """Predictive sweep over every AOI; returns cells-triggered per AOI."""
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
            if deps.settings.alert.level == "comune":
                out[aoi_id] = out.get(aoi_id, 0) + await _comune_forecast(deps, fc, hazard)
                continue
            triggered = sorted(
                (c for c in fc.cell_results if level_at_least(c.level, min_level)),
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
