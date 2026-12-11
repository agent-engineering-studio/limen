"""I job con un modello, registrati dal servizio `lab-agents`.

Il core (`limen worker`) non ha chiavi LLM: raccoglie, calcola e allerta, sempre
con testo deterministico. Qui girano la narrativa delle regioni, il revisore
di fedeltà, la raccolta degli eventi dalla stampa, la qualità dei dati, il
planner e il decisore AI del laboratorio, la verifica settimanale degli
agenti. Gli id dei job sono quelli di prima, così la storia in `job_runs`
continua. Un job che esce con ``BudgetSuperatoError`` ripiega sul testo
deterministico, come prima: il tetto mensile lo applica `llm_factory/budget.py`.

Una replica sola, come il worker: `briefing_enrichment` ha un lock di processo.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from apscheduler import AsyncScheduler, ConflictPolicy
from apscheduler.triggers.cron import CronTrigger

from limen.api.jobs._tracking import track_job, tracked
from limen.api.jobs.briefing_enrichment import run_briefing_enrichment
from limen.api.jobs.fedelta_racconti import run_fedelta_racconti
from limen.api.jobs.ids import (
    JOB_BRIEFING_ENRICHMENT,
    JOB_FEDELTA_RACCONTI,
    JOB_LAB_DECIDER,
    JOB_LAB_PLANNER,
    JOB_LIVE_EVAL,
    JOB_QUALITA_DATI,
    JOB_RACCOLTA_EVENTI,
)
from limen.api.jobs.raccolta_eventi import run_raccolta_eventi
from limen.api.jobs.registration import _deferred_interval
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.lab_agents.decider import run_lab_decider
from limen.lab_agents.dependencies import LabAgentsDependencies
from limen.lab_agents.live_eval import run_live_eval
from limen.lab_agents.schedule import ai_jobs

log = get_logger(__name__)

#: I giorni del cron, da ``AiJob.weekday`` (0 = lunedì, come ``datetime.weekday``).
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


async def run_qualita_dati(deps: LabAgentsDependencies) -> dict[str, Any]:
    """Il riepilogo sulla qualità dei dati, con la sintesi dell'AI se risponde.

    Si traccia da sé e scrive le metriche per intero: `settimana_prima` le
    rilegge da `job_runs` fra sette giorni, e `track_job` terrebbe solo i conteggi.
    """
    from limen.cli.qualita_dati import riepilogo

    async with tracked(JOB_QUALITA_DATI) as metrics:
        out = await riepilogo(client=deps.llm_factory.create("Briefing"))
        metrics.update(out)
    return out


def planner_hazard(today: datetime) -> str:
    """Un pericolo per sessione, a rotazione: una sessione al giorno, tre pericoli."""
    hazards = [h.value for h in HazardType]
    return hazards[today.toordinal() % len(hazards)]


async def run_lab_planner(deps: LabAgentsDependencies) -> dict[str, Any]:
    """Una sessione del planner, se il tetto delle proposte del giorno non è finito.

    Il tetto si guarda *prima* della chiamata al modello: una sessione a
    tetto pieno spenderebbe il gateway per proposte che il registro scarta.
    """
    from limen.cli import lab_plan
    from limen.core import lab_broker, lab_control
    from limen.data.repos import lab_proposte_repo

    if not deps.settings.lab.planner_allowed:
        return {"status": "skipped", "reason": "LAB__PLANNER_ALLOWED=false"}
    if await lab_control.is_paused():
        log.info("lab.planner.in_pausa")
        return {"status": "skipped", "reason": "laboratorio in pausa"}
    registrate, _ = await lab_proposte_repo.oggi(baseline=False)
    if lab_broker.daily_budget_left(registrate, lab_broker.policy()) == 0:
        log.info("lab.planner.cap_reached", registered=registrate)
        return {"status": "skipped", "reason": "tetto giornaliero delle proposte"}
    return await lab_plan.session(planner_hazard(datetime.now(UTC)), baseline=False)


def _runners() -> dict[str, Any]:
    return {
        # La narrativa, dopo lo sweep (#78): registrata sempre, la condizione vera
        # («questo sweep è uscito senza narrativa») la conosce solo il job.
        JOB_BRIEFING_ENRICHMENT: track_job(JOB_BRIEFING_ENRICHMENT)(run_briefing_enrichment),
        JOB_FEDELTA_RACCONTI: track_job(JOB_FEDELTA_RACCONTI)(run_fedelta_racconti),
        JOB_RACCOLTA_EVENTI: track_job(JOB_RACCOLTA_EVENTI)(run_raccolta_eventi),
        # Si traccia da sé: vedi `run_qualita_dati`.
        JOB_QUALITA_DATI: run_qualita_dati,
        JOB_LAB_PLANNER: track_job(JOB_LAB_PLANNER)(run_lab_planner),
        JOB_LAB_DECIDER: track_job(JOB_LAB_DECIDER)(run_lab_decider),
        # Si traccia da sé: le metriche (cancelli e verdetto) vanno intere in `job_runs`.
        JOB_LIVE_EVAL: run_live_eval,
    }


async def register_ai_jobs(scheduler: AsyncScheduler, deps: LabAgentsDependencies) -> list[str]:
    """Schedula i job AI con gli orari di :func:`limen.lab_agents.schedule.ai_jobs`.

    Ritorna gli id registrati. La dashboard ``#/lab`` legge gli stessi orari."""
    runners = _runners()
    registered: list[str] = []
    for job in ai_jobs(deps.settings):
        trigger: Any = (
            _deferred_interval(minutes=job.interval_minutes)
            if job.interval_minutes is not None
            # UTC esplicito: le ore sono `*_utc`, e la pagina calcola la prossima
            # corsa in UTC; il fuso del processo non conta.
            else CronTrigger(
                day_of_week=None if job.weekday is None else _WEEKDAYS[job.weekday],
                hour=job.hour_utc,
                minute=job.minute,
                timezone=UTC,
            )
        )
        await scheduler.add_schedule(
            runners[job.job_id],
            args=(deps,),
            trigger=trigger,
            id=job.job_id,
            conflict_policy=ConflictPolicy.replace,
        )
        registered.append(job.job_id)
        log.info(
            "scheduler.registered",
            job=job.job_id,
            interval_minutes=job.interval_minutes,
            hour_utc=job.hour_utc,
        )
    return registered


async def catch_up_missed(
    scheduler: AsyncScheduler, deps: LabAgentsDependencies, *, now: datetime | None = None
) -> list[str]:
    """Lancia una volta i job giornalieri la cui ultima corsa è saltata.

    Lo scheduler vive in memoria: dopo un riavvio (l'host in sospensione, la
    sentinella, un deploy) un ``CronTrigger`` riparte dalla corsa *successiva*,
    e la sessione delle 07 persa col Mac chiuso non torna più. Si recupera solo
    l'ultima corsa dovuta, e solo se da allora il job non è mai partito: un
    deploy a metà giornata non la ripete.
    """
    from limen.data.repos import job_runs_repo

    now = now or datetime.now(UTC)
    runners = _runners()
    launched: list[str] = []
    for job in ai_jobs(deps.settings):
        due = job.last_due(now)
        if due is None:
            continue
        last = await job_runs_repo.latest_global(job.job_id)
        if last is not None and last.started_at >= due:
            continue
        await scheduler.add_job(runners[job.job_id], args=(deps,))
        launched.append(job.job_id)
        log.info("scheduler.catch_up", job=job.job_id, due=due.isoformat())
    return launched


__all__ = [
    "catch_up_missed",
    "planner_hazard",
    "register_ai_jobs",
    "run_lab_planner",
    "run_qualita_dati",
]
