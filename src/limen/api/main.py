"""FastAPI app factory + lifespan.

Lifespan responsibilities (in order):

1. Configure structlog (already done in :mod:`limen.cli.main` when the
   CLI launches us, but we re-configure idempotently when the app is
   imported standalone).
2. Initialise the asyncpg pool.
3. Run pending migrations (idempotent runner from Prompt 1).
4. Build :class:`AppDependencies` (LLM factory resolved here).
5. Start APScheduler + register periodic jobs.
6. Mark ``app.state.ready = True``.

Shutdown is the inverse: stop scheduler → close pool → close shared
httpx client.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from apscheduler import AsyncScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from limen.api.dependencies import AppDependencies
from limen.api.endpoints import all_routers
from limen.api.jobs.html_report import run_html_report
from limen.api.jobs.registration import register_jobs
from limen.config.settings import Settings, get_settings
from limen.core.logging import configure_logging, get_logger
from limen.core.scoring.resolver import HazardNotScorableError, check_scorable
from limen.data.db import close_pool, init_pool
from limen.data.migrate import wait_for_schema
from limen.data.repos import hazards_repo, partitions_repo
from limen.integrations._http import SharedHttpClient
from limen.integrations.iot.mqtt_ingestor import MqttIngestor
from limen.observability.tracing import setup_tracing

if TYPE_CHECKING:
    from limen.agents.llm_factory.base import LlmClientFactory

log = get_logger(__name__)

SCHEMA_NON_PRONTO = (
    "lo schema del database non è pronto: esegui `limen migrate` (o `make migrate`), "
    "oppure avvia limen-core, che applica le migrazioni all'avvio"
)


@asynccontextmanager
async def _lifespan_default(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(level=settings.log_level, json_output=settings.log_json)

    pool = await init_pool(settings.db)
    # Le migrazioni, le password dei ruoli e il database di MLflow li prepara
    # `limen-core` (`limen worker`): l'API aspetta lo schema, non lo applica.
    if not await wait_for_schema():
        raise RuntimeError(SCHEMA_NON_PRONTO)
    # A missing daily partition makes every INSERT land in the DEFAULT one,
    # where retention cannot reach it. Cheap and idempotent, so it runs on
    # every boot rather than only on the scheduler's first tick. Best-effort:
    # the scheduled job retries within hours, and neither this nor the
    # diagnostic below is a reason to refuse to serve the public map.
    try:
        await partitions_repo.ensure()
        await partitions_repo.warn_on_default_rows()
    except Exception as exc:
        log.warning(
            "api.lifespan.partitions_failed",
            error=str(exc),
            error_type=type(exc).__name__,
        )
    # HAZARDS__ENABLED and the `hazards` table are two copies of the same
    # truth (the materialised view cross-joins the table and cannot read
    # settings). A mismatch is a warning: during a deploy one side moves
    # first, and the public map has to keep serving through the gap.
    await hazards_repo.warn_on_config_drift(settings.hazards.enabled)
    # An enabled hazard with no engine or no thresholds file cannot produce a
    # number. Surfaced here rather than as an AttributeError halfway through
    # the hourly sweep; a warning, because the other hazards still score and
    # the public map has to keep serving.
    for hazard in settings.hazards.enabled:
        try:
            check_scorable(hazard)
        except HazardNotScorableError as exc:
            log.warning("hazards.not_scorable", hazard=hazard.value, error=str(exc))
    deps = await AppDependencies.build(pool=pool, settings=settings)
    app.state.deps = deps
    app.state.ready = True
    app.state.ready_detail = "pool + migrations OK"

    # Lo scheduler vive nel processo `worker` (#77). Con
    # `SCHEDULER__ENABLED=false` l'API è HTTP puro: prima, uno sweep nazionale
    # e le richieste della mappa condividevano un solo event loop, e il
    # commento in `risk_scoring.py` racconta che l'API andava in timeout
    # durante lo sweep — `asyncio.to_thread` era il cerotto.
    scheduler: AsyncScheduler | None = None
    if settings.scheduler.enabled:
        scheduler = AsyncScheduler()
        await scheduler.__aenter__()
        await register_jobs(scheduler, deps)
        await scheduler.start_in_background()
    else:
        log.info("api.lifespan.scheduler_disabled", reason="jobs run in the worker process")
    app.state.scheduler = scheduler

    if (
        settings.scheduler.enabled
        and deps.settings.report.html_enabled
        and deps.settings.report.html_run_at_startup
    ):

        async def _kickoff_report() -> None:
            try:
                await run_html_report(deps)
            except Exception as exc:  # never break startup
                log.warning("api.lifespan.report_kickoff.failed", error=str(exc))

        app.state.report_kickoff_task = asyncio.create_task(_kickoff_report())

    # L'ingestor IoT è un consumer MQTT, cioè un batch: sta nel worker. Nel
    # processo API partirebbe una seconda sottoscrizione allo stesso topic.
    ingestor: MqttIngestor | None = None
    if settings.enable_insitu and settings.scheduler.enabled:
        sigma_v = (
            deps.thresholds.kinematic.sigma_v if deps.thresholds.kinematic is not None else None
        )
        ingestor = MqttIngestor(settings.iot, sigma_v=sigma_v)
        await ingestor.start()
        log.info("api.lifespan.iot.started")
    app.state.iot_ingestor = ingestor
    log.info("api.lifespan.started")

    try:
        yield
    finally:
        task = getattr(app.state, "report_kickoff_task", None)
        if task is not None:
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
        if ingestor is not None:
            with contextlib.suppress(Exception):
                await ingestor.stop()
        if scheduler is not None:
            with contextlib.suppress(Exception):
                await scheduler.stop()
            with contextlib.suppress(Exception):
                await scheduler.__aexit__(None, None, None)
        await SharedHttpClient.aclose()
        await close_pool()
        app.state.ready = False
        log.info("api.lifespan.stopped")


def _build_lifespan_for(deps: AppDependencies, scheduler: AsyncScheduler | None):  # type: ignore[no-untyped-def]
    """Wrap a pre-built deps + optional scheduler into a lifespan.

    Tests use this to inject :class:`StubLlmClientFactory` and to skip
    scheduler startup (the scheduler is exercised in dedicated tests).
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.deps = deps
        app.state.ready = True
        app.state.ready_detail = "test wiring"
        app.state.scheduler = scheduler
        log.info("api.lifespan.started", mode="injected")
        try:
            yield
        finally:
            app.state.ready = False
            log.info("api.lifespan.stopped", mode="injected")

    return lifespan


def _apply_middleware(app: FastAPI, settings: Settings) -> None:
    # The national report and alert lists are tens-of-KB JSON: gzip cuts
    # them ~5-10x for browsers on slow links.
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    # Nessuna credenziale: `allow_credentials=True` esisteva solo per il
    # cookie di sessione, e l'autenticazione utente non c'è più (#69). Una
    # mappa pubblica in sola lettura non ha niente da mandare cross-origin
    # oltre alla richiesta stessa.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.api.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def _register_routes(app: FastAPI) -> None:
    for router in all_routers():
        app.include_router(router)


def build_app(
    *,
    settings: Settings | None = None,
    llm_factory: LlmClientFactory | None = None,  # noqa: ARG001 — reserved for future use
) -> FastAPI:
    """Construct the production-shaped FastAPI app.

    Uses the default lifespan (boots the pool, applies migrations,
    builds deps, starts APScheduler). Pass ``llm_factory`` only when
    you want to force a specific provider while still using the
    default lifespan — most tests prefer :func:`build_app_with_deps`.
    """
    s = settings or get_settings()
    app = FastAPI(
        title="Limen — landslide-risk monitoring API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        root_path=s.api.root_path,
        lifespan=_lifespan_default,
    )
    _apply_middleware(app, s)
    _register_routes(app)
    if s.api.otel_otlp_endpoint:
        setup_tracing(
            app,
            otlp_endpoint=s.api.otel_otlp_endpoint,
            service_name=s.api.otel_service_name,
        )
    return app


def build_app_with_deps(
    deps: AppDependencies,
    *,
    scheduler: AsyncScheduler | None = None,
) -> FastAPI:
    """Construct a FastAPI app wired with a pre-built :class:`AppDependencies`.

    The test path: build the deps (with a stub LLM factory + the
    testcontainer pool), then build the app around them. No APScheduler
    is started by default — tests exercise the scheduler separately.
    """
    s = deps.settings
    app = FastAPI(
        title="Limen — landslide-risk monitoring API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        root_path=s.api.root_path,
        lifespan=_build_lifespan_for(deps, scheduler),
    )
    _apply_middleware(app, s)
    _register_routes(app)
    if s.api.otel_otlp_endpoint:
        setup_tracing(
            app,
            otlp_endpoint=s.api.otel_otlp_endpoint,
            service_name=s.api.otel_service_name,
        )
    return app


# Convenience for `limen serve` / uvicorn factory-style discovery.
def factory() -> FastAPI:  # pragma: no cover
    return build_app()
