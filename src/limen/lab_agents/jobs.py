"""I job con un modello, registrati dal servizio `lab-agents`.

Il core (`limen worker`) non ha chiavi LLM: raccoglie, calcola e allerta, sempre
con testo deterministico. Qui girano la narrativa delle regioni, il revisore
di fedeltà, la raccolta degli eventi dalla stampa, la qualità dei dati, il
planner e il decisore AI del laboratorio. Gli id dei job sono quelli di prima,
così la storia in `job_runs` continua. Un job che esce con ``BudgetSuperatoError`` ripiega sul testo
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
    JOB_QUALITA_DATI,
    JOB_RACCOLTA_EVENTI,
)
from limen.api.jobs.raccolta_eventi import run_raccolta_eventi
from limen.api.jobs.registration import _deferred_interval
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.lab_agents.decider import run_lab_decider
from limen.lab_agents.dependencies import LabAgentsDependencies

log = get_logger(__name__)

_DOPO_LA_NOTTE_ORE = 3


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


async def register_ai_jobs(scheduler: AsyncScheduler, deps: LabAgentsDependencies) -> list[str]:
    """Schedula i job AI. Ritorna gli id registrati."""
    registered: list[str] = []
    llm = deps.settings.llm
    planner_hour = deps.settings.lab.planner_hour_utc

    # La narrativa, dopo lo sweep (#78): registrata sempre, la condizione vera
    # («questo sweep è uscito senza narrativa») la conosce solo il job.
    await scheduler.add_schedule(
        track_job(JOB_BRIEFING_ENRICHMENT)(run_briefing_enrichment),
        args=(deps,),
        trigger=_deferred_interval(minutes=llm.briefing_interval_minutes),
        id=JOB_BRIEFING_ENRICHMENT,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_BRIEFING_ENRICHMENT)
    log.info(
        "scheduler.registered",
        job=JOB_BRIEFING_ENRICHMENT,
        interval_minutes=llm.briefing_interval_minutes,
    )

    await scheduler.add_schedule(
        track_job(JOB_FEDELTA_RACCONTI)(run_fedelta_racconti),
        args=(deps,),
        trigger=CronTrigger(hour=llm.fedelta_ora_utc, minute=0),
        id=JOB_FEDELTA_RACCONTI,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_FEDELTA_RACCONTI)
    log.info("scheduler.registered", job=JOB_FEDELTA_RACCONTI, hour_utc=llm.fedelta_ora_utc)

    await scheduler.add_schedule(
        track_job(JOB_RACCOLTA_EVENTI)(run_raccolta_eventi),
        args=(deps,),
        trigger=CronTrigger(hour=llm.eventi_ora_utc, minute=10),
        id=JOB_RACCOLTA_EVENTI,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_RACCOLTA_EVENTI)
    log.info("scheduler.registered", job=JOB_RACCOLTA_EVENTI, hour_utc=llm.eventi_ora_utc)

    # Tre ore dopo l'inizio della notte del core: ne legge gli errori di
    # stanotte, quando i passi lunghi sono in genere finiti.
    notte = (deps.settings.scheduler.nightly_hour_utc + _DOPO_LA_NOTTE_ORE) % 24
    await scheduler.add_schedule(
        run_qualita_dati,
        args=(deps,),
        trigger=CronTrigger(hour=notte, minute=0),
        id=JOB_QUALITA_DATI,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_QUALITA_DATI)
    log.info("scheduler.registered", job=JOB_QUALITA_DATI, hour_utc=notte)

    await scheduler.add_schedule(
        track_job(JOB_LAB_PLANNER)(run_lab_planner),
        args=(deps,),
        trigger=CronTrigger(hour=planner_hour, minute=0),
        id=JOB_LAB_PLANNER,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_LAB_PLANNER)
    log.info("scheduler.registered", job=JOB_LAB_PLANNER, hour_utc=planner_hour)

    # Il decisore: ogni ora (di default) decide quello che aspetta, anche le
    # proposte della sessione del planner, e chiude gli esiti delle decisioni passate.
    decider_minutes = deps.settings.lab.decider_interval_minutes
    await scheduler.add_schedule(
        track_job(JOB_LAB_DECIDER)(run_lab_decider),
        args=(deps,),
        trigger=_deferred_interval(minutes=decider_minutes),
        id=JOB_LAB_DECIDER,
        conflict_policy=ConflictPolicy.replace,
    )
    registered.append(JOB_LAB_DECIDER)
    log.info("scheduler.registered", job=JOB_LAB_DECIDER, interval_minutes=decider_minutes)
    return registered


__all__ = ["planner_hazard", "register_ai_jobs", "run_lab_planner", "run_qualita_dati"]
