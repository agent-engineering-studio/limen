"""``limen lab agents`` — il servizio dei job con un modello (Task 5).

Un processo a una replica, come il worker: pool, `LabAgentsDependencies` con la
factory LLM, APScheduler con `register_ai_jobs` e il battito. Non migra
(lo fa `limen-core`): aspetta lo schema. Si collega come `limen_lab_agents`
(`DB__LAB_AGENTS_PASSWORD`), quindi scrive solo quello che la migrazione 125
gli concede; come proprietario rifiuta di partire, salvo
`LAB__AGENTS_ALLOW_OWNER=true`.

``--health`` esce 0 se l'ultimo battito è recente, come ``limen worker --health``.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys
from typing import Any

from limen.api.jobs.ids import JOB_LAB_AGENTS_HEARTBEAT
from limen.config.settings import get_settings
from limen.core.logging import get_logger

log = get_logger(__name__)


def owner_refusal(current_user: str, *, allow_owner: bool) -> str | None:
    """Perché `lab-agents` non parte con questo ruolo; ``None`` se può.

    Chiuso per difetto: con `DB__LAB_AGENTS_PASSWORD` vuoto la compose lo collega
    come `limen`, il proprietario di ogni tabella, e un servizio con le chiavi
    dei modelli non deve girare con quel potere per una dimenticanza. Nemmeno
    `limen_lab` va bene: quel ruolo non scrive la verità (125).
    """
    if current_user == "limen_lab_agents" or allow_owner:
        return None
    return (
        f"lab-agents si collega come {current_user!r}, non come limen_lab_agents: imposta "
        "DB__LAB_AGENTS_PASSWORD (oppure LAB__AGENTS_ALLOW_OWNER=true solo in sviluppo)"
    )


async def run(args: Any) -> int:
    from limen.cli import worker

    if getattr(args, "health", False):
        return await worker.health(JOB_LAB_AGENTS_HEARTBEAT)

    from apscheduler import AsyncScheduler

    from limen.data.db import close_pool, init_pool
    from limen.data.migrate import wait_for_schema
    from limen.data.repos import job_runs_repo
    from limen.integrations._http import SharedHttpClient
    from limen.lab_agents.dependencies import LabAgentsDependencies
    from limen.lab_agents.jobs import catch_up_missed, register_ai_jobs

    settings = get_settings()
    await init_pool(settings.db)
    try:
        if not await wait_for_schema():
            log.error("lab_agents.schema.mancante")
            return 1
        from limen.data.db import acquire

        async with acquire() as conn:
            utente = str(await conn.fetchval("SELECT current_user"))
        if motivo := owner_refusal(utente, allow_owner=settings.lab.agents_allow_owner):
            log.error("lab_agents.ruolo_non_ammesso", user=utente)
            sys.stderr.write(motivo + "\n")
            return 1
        await job_runs_repo.chiudi_interrotte(heartbeat_job=JOB_LAB_AGENTS_HEARTBEAT)
        deps = LabAgentsDependencies.build(settings=settings)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop.set)

        async with AsyncScheduler() as scheduler:
            registered = await register_ai_jobs(scheduler, deps)
            await scheduler.start_in_background()
            await catch_up_missed(scheduler, deps)
            log.info("lab_agents.started", jobs=len(registered))
            sentinella = worker.Sentinella(worker._watchdog_seconds())
            sentinella.avvia()
            heartbeat = asyncio.create_task(
                worker._heartbeat_loop(
                    stop, sentinella=sentinella, settings=settings, job_id=JOB_LAB_AGENTS_HEARTBEAT
                )
            )
            await stop.wait()
            log.info("lab_agents.stopping")
            sentinella.ferma()
            heartbeat.cancel()
            with contextlib.suppress(BaseException):
                await heartbeat
            with contextlib.suppress(Exception):
                await scheduler.stop()
        await SharedHttpClient.aclose()
    finally:
        await close_pool()
    log.info("lab_agents.stopped")
    return 0


def add_parser(lab_actions: Any) -> None:
    pr = lab_actions.add_parser(
        "agents", help="il servizio dei job con un modello: narrativa, fedeltà, eventi, planner"
    )
    pr.add_argument("--health", action="store_true", help="0 se il battito è recente")


__all__ = ["add_parser", "run"]
