"""Register Limen's periodic jobs on an :class:`AsyncScheduler`.

Idempotent: each job has a stable ``id`` so re-running ``register_jobs``
(e.g. after a lifespan restart in tests) replaces the previous schedule
rather than stacking.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from apscheduler import AsyncScheduler, ConflictPolicy
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from limen.api.dependencies import AppDependencies
from limen.api.jobs._tracking import track_job
from limen.api.jobs.alert_digest import run_alert_digest
from limen.api.jobs.briefing_enrichment import run_briefing_enrichment
from limen.api.jobs.daily_report import run_daily_report
from limen.api.jobs.dpc_bollettini import run_dpc_bollettini
from limen.api.jobs.fedelta_racconti import run_fedelta_racconti
from limen.api.jobs.firms_monitoring import run_firms_monitoring
from limen.api.jobs.forecast_history import run_forecast_history_job
from limen.api.jobs.forecast_monitoring import run_forecast_monitoring
from limen.api.jobs.hourly_monitoring import run_hourly_monitoring
from limen.api.jobs.html_report import run_html_report
from limen.api.jobs.ingv_sync import run_ingv_sync_job
from limen.api.jobs.iot_partition_rollover import run_iot_partition_rollover_job
from limen.api.jobs.iot_rollup import run_iot_rollup_job
from limen.api.jobs.nightly import run_nightly_pipeline
from limen.api.jobs.nowcast_monitoring import run_nowcast_monitoring
from limen.api.jobs.partitions import run_partitions_job
from limen.api.jobs.raccolta_eventi import run_raccolta_eventi
from limen.api.jobs.verifica_eea import run_verifica_eea
from limen.config.settings import ForecastSettings
from limen.core.logging import get_logger

log = get_logger(__name__)

# Ri-esportati da `ids` per non rompere gli import esistenti; la definizione
# vive là per rompere il ciclo con i moduli dei job (#75).
from limen.api.jobs.ids import (  # noqa: E402
    JOB_ALERT_DIGEST,
    JOB_BRIEFING_ENRICHMENT,
    JOB_DAILY_REPORT,
    JOB_DPC_BOLLETTINI,
    JOB_FEDELTA_RACCONTI,
    JOB_FIRMS_MONITORING,
    JOB_FORECAST_HISTORY,
    JOB_FORECAST_MONITORING,
    JOB_HOURLY_MONITORING,
    JOB_HTML_REPORT,
    JOB_INGV_SYNC,
    JOB_IOT_PARTITION_ROLLOVER,
    JOB_IOT_ROLLUP,
    JOB_NIGHTLY,
    JOB_NOWCAST_MONITORING,
    JOB_PARTITIONS,
    JOB_RACCOLTA_EVENTI,
    JOB_VERIFICA_EEA,
)

# Lo sweep orario non aspetta un intervallo intero dopo l'avvio: ogni deploy o
# riavvio del worker lasciava la mappa ferma fino a un'ora in più (il 9 ottobre
# 2026, tra due riavvii e un deploy, quasi tre ore senza sweep). Il rinvio
# lungo serviva quando i job giravano nell'API e lo sweep al boot affamava
# `/ready`; dal #77 girano nel worker, che non serve richieste. Due minuti
# lasciano finire l'avvio del pool e la registrazione degli altri job.
_SWEEP_AFTER_BOOT = timedelta(minutes=2)


def _deferred_interval(
    *,
    minutes: int = 0,
    hours: int = 0,
    seconds: int = 0,
    first_after: timedelta | None = None,
) -> IntervalTrigger:
    """Interval trigger whose FIRST fire is one interval out, not at boot.

    APScheduler fires an ``IntervalTrigger`` immediately when the schedule is
    added. With several heavy sweeps registered at once, that stampedes the
    shared event loop at startup and starves the ``/ready`` health endpoint
    until the boot-time sweeps finish (``make up`` then times out waiting).
    Deferring the first fire by one interval keeps startup responsive; the
    jobs still run on their normal cadence in the background. Boot-time output
    where genuinely wanted comes from explicit paths (the report startup
    kickoff, ``limen monitor-once``), not from the scheduler.

    ``first_after`` shortens the first wait without changing the cadence.
    """
    delta = timedelta(minutes=minutes, hours=hours, seconds=seconds)
    return IntervalTrigger(
        minutes=minutes,
        hours=hours,
        seconds=seconds,
        start_time=datetime.now(UTC) + (first_after if first_after is not None else delta),
    )


def _forecast_alerts_trigger(
    forecast: ForecastSettings, *, start_time: datetime | None = None
) -> CronTrigger:
    """Gli avvisi di previsione a orari fissi UTC (#489).

    La prossima corsa dipende solo dall'orologio: un riavvio del worker non la
    sposta, e non parte niente al boot. ``start_time`` serve ai test.
    """
    return CronTrigger(
        hour=",".join(str(h) for h in sorted(set(forecast.hours_utc))),
        minute=forecast.minute,
        timezone=UTC,
        start_time=start_time if start_time is not None else datetime.now(UTC),
    )


async def register_jobs(scheduler: AsyncScheduler, deps: AppDependencies) -> list[str]:
    """Schedule every Limen periodic job. Returns the list of job ids registered."""
    cfg = deps.settings.scheduler
    registered: list[str] = []

    if cfg.enable_hourly_monitoring:
        await scheduler.add_schedule(
            track_job(JOB_HOURLY_MONITORING)(run_hourly_monitoring),
            args=(deps,),
            trigger=_deferred_interval(
                minutes=cfg.hourly_monitoring_minutes, first_after=_SWEEP_AFTER_BOOT
            ),
            id=JOB_HOURLY_MONITORING,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_HOURLY_MONITORING)
        log.info(
            "scheduler.registered",
            job=JOB_HOURLY_MONITORING,
            interval_minutes=cfg.hourly_monitoring_minutes,
        )

    if deps.settings.forecast.enabled:
        await scheduler.add_schedule(
            track_job(JOB_FORECAST_MONITORING)(run_forecast_monitoring),
            args=(deps,),
            trigger=_forecast_alerts_trigger(deps.settings.forecast),
            id=JOB_FORECAST_MONITORING,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_FORECAST_MONITORING)
        log.info(
            "scheduler.registered",
            job=JOB_FORECAST_MONITORING,
            hours_utc=sorted(set(deps.settings.forecast.hours_utc)),
            minute=deps.settings.forecast.minute,
            horizon_hours=deps.settings.forecast.horizon_hours,
        )

    # Digest degli alert (#59). Registrato quando il rate limit è attivo: è
    # l'unica cosa che svuota la coda, e senza di esso un ciclo trattenuto
    # resterebbe in `alert_aggregates` per sempre — silenzio che sembra calma.
    if deps.settings.notifications.rate_limit.enabled:
        await scheduler.add_schedule(
            track_job(JOB_ALERT_DIGEST)(run_alert_digest),
            args=(deps,),
            trigger=_deferred_interval(
                minutes=deps.settings.notifications.rate_limit.digest_interval_minutes
            ),
            id=JOB_ALERT_DIGEST,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_ALERT_DIGEST)
        log.info(
            "scheduler.registered",
            job=JOB_ALERT_DIGEST,
            interval_minutes=deps.settings.notifications.rate_limit.digest_interval_minutes,
        )

    # Lo stesso job porta il riepilogo agli iscritti del bot (#838): resta
    # registrato anche con il report degli operatori spento.
    if deps.settings.report.enabled or deps.settings.notifications.telegram.subscriptions.enabled:
        await scheduler.add_schedule(
            track_job(JOB_DAILY_REPORT)(run_daily_report),
            args=(deps,),
            trigger=CronTrigger(hour=deps.settings.report.hour_utc, minute=0),
            id=JOB_DAILY_REPORT,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_DAILY_REPORT)
        log.info(
            "scheduler.registered",
            job=JOB_DAILY_REPORT,
            hour_utc=deps.settings.report.hour_utc,
        )

    if deps.settings.report.html_enabled:
        await scheduler.add_schedule(
            track_job(JOB_HTML_REPORT)(run_html_report),
            args=(deps,),
            trigger=_deferred_interval(hours=deps.settings.report.html_interval_hours),
            id=JOB_HTML_REPORT,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_HTML_REPORT)
        log.info(
            "scheduler.registered",
            job=JOB_HTML_REPORT,
            interval_hours=deps.settings.report.html_interval_hours,
        )

    if deps.settings.nowcast.enabled:
        await scheduler.add_schedule(
            track_job(JOB_NOWCAST_MONITORING)(run_nowcast_monitoring),
            args=(deps,),
            trigger=_deferred_interval(minutes=deps.settings.nowcast.interval_minutes),
            id=JOB_NOWCAST_MONITORING,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_NOWCAST_MONITORING)
        log.info(
            "scheduler.registered",
            job=JOB_NOWCAST_MONITORING,
            interval_minutes=deps.settings.nowcast.interval_minutes,
            min_intensity_mmh=deps.settings.nowcast.min_intensity_mmh,
        )

    # Fail-closed on the MAP_KEY: an unset key means no FIRMS feed, so the
    # job is not scheduled at all rather than waking up to log a skip.
    if deps.settings.firms.active:
        await scheduler.add_schedule(
            track_job(JOB_FIRMS_MONITORING)(run_firms_monitoring),
            args=(deps,),
            trigger=_deferred_interval(minutes=deps.settings.firms.interval_minutes),
            id=JOB_FIRMS_MONITORING,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_FIRMS_MONITORING)
        log.info(
            "scheduler.registered",
            job=JOB_FIRMS_MONITORING,
            interval_minutes=deps.settings.firms.interval_minutes,
            sources=deps.settings.firms.sources,
            min_hotspots=deps.settings.firms.min_hotspots,
        )

    if cfg.enable_dpc_bollettini:
        await scheduler.add_schedule(
            track_job(JOB_DPC_BOLLETTINI)(run_dpc_bollettini),
            args=(deps,),
            trigger=_deferred_interval(minutes=cfg.dpc_bollettini_minutes),
            id=JOB_DPC_BOLLETTINI,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_DPC_BOLLETTINI)
        log.info(
            "scheduler.registered",
            job=JOB_DPC_BOLLETTINI,
            interval_minutes=cfg.dpc_bollettini_minutes,
        )

    if cfg.enable_ingv_sync:
        await scheduler.add_schedule(
            track_job(JOB_INGV_SYNC)(run_ingv_sync_job),
            args=(deps,),
            trigger=_deferred_interval(minutes=cfg.ingv_sync_minutes),
            id=JOB_INGV_SYNC,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_INGV_SYNC)
        log.info("scheduler.registered", job=JOB_INGV_SYNC, interval_minutes=cfg.ingv_sync_minutes)

    # Unconditional: partitions must exist whatever the cache-cleanup
    # backend is, and retention has nowhere else to run.
    await scheduler.add_schedule(
        track_job(JOB_PARTITIONS)(run_partitions_job),
        args=(deps,),
        trigger=_deferred_interval(hours=cfg.partitions_interval_hours),
        id=JOB_PARTITIONS,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_PARTITIONS)
    log.info(
        "scheduler.registered",
        job=JOB_PARTITIONS,
        interval_hours=cfg.partitions_interval_hours,
    )

    if deps.settings.enable_insitu:
        await scheduler.add_schedule(
            track_job(JOB_IOT_ROLLUP)(run_iot_rollup_job),
            args=(deps,),
            trigger=_deferred_interval(minutes=deps.settings.iot.rollup_minutes),
            id=JOB_IOT_ROLLUP,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_IOT_ROLLUP)
        log.info(
            "scheduler.registered",
            job=JOB_IOT_ROLLUP,
            interval_minutes=deps.settings.iot.rollup_minutes,
        )

    # Le partizioni servono a chiunque scriva `sensor_observations`, anche al
    # solo ingestore v2 (#252) con `enable_insitu` spento: senza, finita la
    # finestra ogni INSERT fallirebbe con «no partition of relation found».
    if deps.settings.enable_insitu or deps.settings.iot.cittadini.enabled:
        await scheduler.add_schedule(
            track_job(JOB_IOT_PARTITION_ROLLOVER)(run_iot_partition_rollover_job),
            args=(deps,),
            trigger=CronTrigger(day=2, hour=2, minute=0),
            id=JOB_IOT_PARTITION_ROLLOVER,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(JOB_IOT_PARTITION_ROLLOVER)
        log.info(
            "scheduler.registered",
            job=JOB_IOT_PARTITION_ROLLOVER,
            cron="day 02 02:00",
        )

    # Il briefing narrativo, dopo lo sweep (#78). Registrato sempre: la
    # condizione vera — "questo sweep è uscito senza narrativa" — la conosce
    # solo il job, e un tick che non trova candidati costa una query.
    await scheduler.add_schedule(
        track_job(JOB_BRIEFING_ENRICHMENT)(run_briefing_enrichment),
        args=(deps,),
        trigger=_deferred_interval(minutes=deps.settings.llm.briefing_interval_minutes),
        id=JOB_BRIEFING_ENRICHMENT,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_BRIEFING_ENRICHMENT)
    log.info(
        "scheduler.registered",
        job=JOB_BRIEFING_ENRICHMENT,
        interval_minutes=deps.settings.llm.briefing_interval_minutes,
    )

    # Il revisore di fedeltà, una volta per sera. Registrato sempre, come il
    # briefing: se LLM__MODELS__FEDELTA non è dichiarato il job lo dice e finisce.
    ora_revisore = deps.settings.llm.fedelta_ora_utc
    await scheduler.add_schedule(
        track_job(JOB_FEDELTA_RACCONTI)(run_fedelta_racconti),
        args=(deps,),
        trigger=CronTrigger(hour=ora_revisore, minute=0),
        id=JOB_FEDELTA_RACCONTI,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_FEDELTA_RACCONTI)
    log.info("scheduler.registered", job=JOB_FEDELTA_RACCONTI, hour_utc=ora_revisore)

    # La raccolta degli eventi dalla stampa (#347), una volta al giorno.
    # Registrata sempre: senza LLM__MODELS__EVENTI il job lo dice e finisce.
    ora_raccolta = deps.settings.llm.eventi_ora_utc
    await scheduler.add_schedule(
        track_job(JOB_RACCOLTA_EVENTI)(run_raccolta_eventi),
        args=(deps,),
        trigger=CronTrigger(hour=ora_raccolta, minute=10),
        id=JOB_RACCOLTA_EVENTI,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_RACCOLTA_EVENTI)
    log.info("scheduler.registered", job=JOB_RACCOLTA_EVENTI, hour_utc=ora_raccolta)

    # Se l'EEA risponde, una volta al giorno (la pagina «Salute»): le sue
    # chiamate partono solo con l'ingest, e senza la sonda un servizio sospeso
    # si scoprirebbe all'ingest successivo. Una richiesta di pochi KB.
    await scheduler.add_schedule(
        track_job(JOB_VERIFICA_EEA)(run_verifica_eea),
        args=(deps,),
        trigger=CronTrigger(hour=5, minute=40),
        id=JOB_VERIFICA_EEA,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_VERIFICA_EEA)
    log.info("scheduler.registered", job=JOB_VERIFICA_EEA, cron="05:40 UTC")

    # La notte in un job solo: shadow, drift, retrain, forecast history,
    # partizioni, retention. Gli schedule autonomi dei primi quattro non
    # esistono più — si incrociavano fra loro e con lo sweep orario.
    await scheduler.add_schedule(
        track_job(JOB_NIGHTLY)(run_nightly_pipeline),
        args=(deps,),
        trigger=CronTrigger(hour=cfg.nightly_hour_utc, minute=0),
        id=JOB_NIGHTLY,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_NIGHTLY)
    log.info("scheduler.registered", job=JOB_NIGHTLY, hour_utc=cfg.nightly_hour_utc)

    # La previsione per cella: fuori dalla notte, quattro volte al giorno.
    # Un solo schedule — la notte non la ricalcola più, così non gira due
    # volte.
    ore = ",".join(str(h) for h in sorted(set(cfg.forecast_cells_hours_utc)))
    await scheduler.add_schedule(
        track_job(JOB_FORECAST_HISTORY)(run_forecast_history_job),
        args=(deps,),
        trigger=CronTrigger(hour=ore, minute=cfg.forecast_cells_minute),
        id=JOB_FORECAST_HISTORY,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_FORECAST_HISTORY)
    log.info("scheduler.registered", job=JOB_FORECAST_HISTORY, hours_utc=ore)

    return registered
