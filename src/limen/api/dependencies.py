"""Dependency container + FastAPI ``Depends`` providers.

The container is built once at lifespan start and lives as
``app.state.deps``. Route handlers receive it via the
:data:`DepsDep` annotated alias instead of reading globals.

Keeping every dependency in a single dataclass makes the test wiring
explicit: tests construct a :class:`AppDependencies` with a stub LLM
factory + a per-test pool and hand it to :func:`build_app_with_deps`.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Header, HTTPException, Request

from limen.agents.grounding.service import GroundingService
from limen.agents.llm_factory.base import LlmClientFactory
from limen.config.settings import Settings, get_settings
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.core.models.risk import HazardBreakdown
from limen.core.scoring.base import ScoringEngine
from limen.core.scoring.engine import MultiFactorScoringEngine
from limen.core.scoring.regional_thresholds import (
    RegionalThresholds,
    load_regional_thresholds,
)
from limen.core.scoring.resolver import resolve_challenger, resolve_scoring_engine
from limen.data.caching.postgres_cache import DistributedCache, PostgresCache
from limen.data.object_store import ObjectStore, build_object_store
from limen.integrations.openmeteo.client import OpenMeteoHttpClient
from limen.integrations.openmeteo.redundancy import RunHealth, default_health
from limen.notifications.dispatcher import (
    NotificationDispatcher,
    build_default_dispatcher,
)

if TYPE_CHECKING:
    import asyncpg

    from limen.agents.workflow_runtime.builder import Workflow
    from limen.agents.workflows.main_workflow import WorkflowProfile


@dataclass(slots=True)
class AppDependencies:
    """Process-wide DI container; built once in the lifespan."""

    settings: Settings
    pool: asyncpg.Pool
    cache: DistributedCache
    object_store: ObjectStore
    llm_factory: LlmClientFactory
    thresholds: RegionalThresholds
    engine: MultiFactorScoringEngine
    notification_dispatcher: NotificationDispatcher
    # V2 — the resolved engine (V1 by default, V2 when promoted) + the
    # shadow challenger. The workflow injects both into its scoring
    # executors via the settings-driven resolver.
    scoring_engine: ScoringEngine[HazardBreakdown] | None = None
    challenger_engine: ScoringEngine[HazardBreakdown] | None = None
    # V2.x — KG grounding service, only constructed when `kg.enabled` is true.
    grounding_service: GroundingService | None = None
    # Il meteo che il riquadro della cella chiede (#159): lo stesso client, e
    # quindi la stessa istanza, del punteggio.
    openmeteo: OpenMeteoHttpClient = field(default_factory=OpenMeteoHttpClient)
    # Quali corse sono ferme (#859): la forbice della cella non le conta.
    weather_health: RunHealth = field(default_factory=default_health)

    @classmethod
    async def build(
        cls,
        *,
        pool: asyncpg.Pool,
        settings: Settings | None = None,
        llm_factory: LlmClientFactory | None = None,
        notification_dispatcher: NotificationDispatcher | None = None,
    ) -> AppDependencies:
        """Construct the container around an already-initialised pool.

        ``llm_factory`` defaults to the env-resolved factory; tests pass
        :class:`StubLlmClientFactory` instead. ``notification_dispatcher``
        defaults to one wired from :class:`NotificationsSettings`; tests
        pass a stub dispatcher with no real channels.
        """
        # Late imports keep `import limen.api.dependencies` cheap and
        # avoid pulling the agents subsystem unless we're actually
        # wiring the API.
        from limen.agents.llm_factory.resolver import resolve_llm_factory

        s = settings or get_settings()
        factory = llm_factory or resolve_llm_factory(s)
        thresholds = load_regional_thresholds()
        dispatcher = notification_dispatcher or build_default_dispatcher(s.notifications)
        # The resolver returns the V1 engine on any failure — the V2 ML
        # engine is opt-in via SCORING__ENGINE=ml AND a successfully
        # registered MLflow model.
        champion = resolve_scoring_engine(settings=s, thresholds=thresholds)
        challenger = resolve_challenger(settings=s, thresholds=thresholds)
        cache = PostgresCache()
        grounding = GroundingService(settings=s.kg, cache=cache) if s.kg.enabled else None

        return cls(
            settings=s,
            pool=pool,
            cache=cache,
            object_store=build_object_store(s.object_store),
            llm_factory=factory,
            thresholds=thresholds,
            engine=MultiFactorScoringEngine(thresholds),
            notification_dispatcher=dispatcher,
            scoring_engine=champion,
            challenger_engine=challenger,
            grounding_service=grounding,
        )

    def build_workflow(
        self,
        *,
        cell_limit: int | None = None,
        hazard: HazardType = DEFAULT_HAZARD,
        profile: WorkflowProfile = "forecast",
    ) -> Workflow:
        """Build a workflow for ``hazard``, bound to this container's factory.

        ``profile`` sceglie la cadenza (#78): lo sweep orario passa
        ``"hourly"`` e ottiene un percorso senza LLM e senza shadow.
        """
        from limen.agents.workflows.main_workflow import (
            WorkflowDeps,
            build_hazard_workflow,
        )

        # The container resolved its engines for the default hazard at build
        # time. Handing them to another hazard's workflow would score, say, a
        # flood sweep with the landslide champion, so let the workflow resolve
        # its own in that case.
        same_hazard = hazard is DEFAULT_HAZARD
        return build_hazard_workflow(
            hazard,
            WorkflowDeps(
                llm_factory=self.llm_factory,
                settings=self.settings,
                notification_dispatcher=self.notification_dispatcher,
                scoring_engine=self.scoring_engine if same_hazard else None,
                challenger_engine=self.challenger_engine if same_hazard else None,
                grounding_service=self.grounding_service,
            ),
            cell_limit=cell_limit,
            profile=profile,
        )


# ---------------------------------------------------------------------------
# FastAPI Depends() shims
# ---------------------------------------------------------------------------
def _get_deps(request: Request) -> AppDependencies:
    deps: AppDependencies | None = getattr(request.app.state, "deps", None)
    if deps is None:
        raise RuntimeError("AppDependencies not initialised — is the app lifespan running?")
    return deps


DepsDep = Annotated[AppDependencies, Depends(_get_deps)]


def _get_engine(deps: DepsDep) -> MultiFactorScoringEngine:
    return deps.engine


EngineDep = Annotated[MultiFactorScoringEngine, Depends(_get_engine)]


def _get_cache(deps: DepsDep) -> DistributedCache:
    return deps.cache


CacheDep = Annotated[DistributedCache, Depends(_get_cache)]


def _get_settings(deps: DepsDep) -> Settings:
    return deps.settings


SettingsDep = Annotated[Settings, Depends(_get_settings)]


#: L'header con cui la pagina `#/installazione` manda il token (#403).
HEADER_TOKEN_INSTALLAZIONE = "X-Limen-Token"


def _richiedi_token_installazione(
    settings: SettingsDep,
    token: Annotated[str | None, Header(alias=HEADER_TOKEN_INSTALLAZIONE)] = None,
) -> None:
    """Le azioni di installazione chiedono il token; fail-closed se non c'è.

    Non è un login (epic #69): nessun utente, nessuna sessione. Il token non
    finisce nei log, e il confronto è a tempo costante.
    """
    atteso = settings.installazione.token
    if atteso is None or not settings.installazione.abilitato:
        raise HTTPException(
            status_code=403,
            detail="Le azioni di installazione sono disabilitate: "
            "INSTALLAZIONE__TOKEN non è impostata sul server.",
        )
    if not token or not hmac.compare_digest(
        token.encode(), atteso.get_secret_value().strip().encode()
    ):
        raise HTTPException(status_code=401, detail="Token di installazione mancante o errato.")


TokenInstallazioneDep = Annotated[None, Depends(_richiedi_token_installazione)]
