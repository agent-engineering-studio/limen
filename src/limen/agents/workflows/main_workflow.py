"""Build the main Limen landslide-risk workflow.

Pipeline (§3.2):

    AreaResolver → StaticFactors → MeteoFetch → SeismicCheck → FireCheck
    [→ SensorFetch if settings.enable_insitu]
    → RiskScoring → EscalationGate → RiskAnalystNode → BriefingNode
    → PersistResult → AlertDispatch

The two LLM-backed nodes (RiskAnalystNode, BriefingNode) are wrapped
as :class:`Executor` so the workflow stays a uniform sequence of
executors, but they are **non-authoritative**: they only annotate the
already-computed numeric breakdown.

Tests assert this invariance: with vs without the LLM step, the
numeric ``cell_results`` are identical.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal

from limen_core.evidence import Cell, Clients, Gathered, gather_report, plan

from limen.agents.chat_agents.briefing import BriefingAgent
from limen.agents.chat_agents.prompts_registry import has_narrative
from limen.agents.chat_agents.risk_analyst import AnalystRun, RiskAnalystAgent
from limen.agents.executors import (
    AlertDispatchExecutor,
    AreaResolverExecutor,
    EscalationGateExecutor,
    FireCheckExecutor,
    FloodForecastFetchExecutor,
    FwiUpdateExecutor,
    MeteoFetchExecutor,
    ObservedRainExecutor,
    PersistResultExecutor,
    RiskScoringExecutor,
    SeismicCheckExecutor,
    SensorFetchExecutor,
    ShadowChallengerExecutor,
    StaticFactorsExecutor,
)
from limen.agents.grounding.service import GroundingService
from limen.agents.llm_factory.base import LlmClientFactory
from limen.agents.workflow_runtime.builder import Workflow, WorkflowBuilder
from limen.agents.workflow_runtime.executor import Executor, handler
from limen.config.settings import EvidenzeSettings, ScoringMode, Settings, get_settings
from limen.core.logging import get_logger
from limen.core.models.context import MonitoringContext
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.core.models.risk import HazardBreakdown
from limen.core.scoring.base import ScoringEngine
from limen.core.scoring.resolver import (
    check_scorable,
    resolve_challenger,
    resolve_scoring_engine,
)
from limen.integrations.dpc.merging_archive import MergingArchive
from limen.notifications.dispatcher import NotificationDispatcher

log = get_logger(__name__)


@dataclass(slots=True)
class WorkflowDeps:
    """Runtime dependencies the workflow needs at build time."""

    llm_factory: LlmClientFactory | None
    """``None`` in `limen-core`, che non ha modelli: nessun nodo narrativo."""
    settings: Settings
    notification_dispatcher: NotificationDispatcher | None = None
    """Optional :class:`NotificationDispatcher`. When ``None`` the alert
    executor falls back to logging only (V1 stub behaviour)."""
    scoring_engine: ScoringEngine[HazardBreakdown] | None = None
    """V2 — when set, the workflow's authoritative scoring uses this
    instance. When ``None`` we resolve from settings (V1 default)."""
    challenger_engine: ScoringEngine[HazardBreakdown] | None = None
    """V2 — shadow challenger. When set and ``settings.scoring.mode`` is
    ``shadow``, the workflow runs it in parallel and logs to ``model_runs``
    without touching ``cell_results``/``assessment``."""
    grounding_service: GroundingService | None = None
    """V2.x — KG advisory grounding. When set and ``settings.kg.enabled``
    is true, the BriefingAgent runs a short-timeout async KG lookup and
    appends citations. Failures degrade silently."""


# ---------------------------------------------------------------------------
# LLM nodes wrapped as executors
# ---------------------------------------------------------------------------
_LEVEL_ORDER = ("None", "Low", "Moderate", "High", "VeryHigh")


def level_reached(cells_by_level: Mapping[str, int], min_level: str) -> bool:
    """True se almeno una cella sta al livello ``min_level`` o sopra.

    Presa dal predicato qui sotto e resa pura perché ha un secondo chiamante
    (#78): il briefing asincrono deve decidere quali regioni raccontare con la
    **stessa** regola che il nodo LLM applicava dentro lo sweep. Due copie
    della soglia sarebbero divergite alla prima taratura di
    ``briefing_min_level``.
    """
    if min_level == "None":
        return True
    floor = _LEVEL_ORDER.index(min_level)
    return any(
        count > 0 and _LEVEL_ORDER.index(level) >= floor
        for level, count in cells_by_level.items()
        if level in _LEVEL_ORDER
    )


def _llm_worthwhile(ctx: MonitoringContext, min_level: str) -> bool:
    """True when the cycle warrants the (slow) LLM narrative.

    Local models take minutes per briefing; running them on every all-quiet
    cycle would blow the hourly budget across 20 AOIs. Hard escalation always
    qualifies; otherwise at least one cell must sit at/above ``min_level``.
    """
    if min_level == "None":
        return True
    if any(r.hard_escalation for r in ctx.cell_results):
        return True
    if ctx.assessment is None:
        return False
    return level_reached(ctx.assessment.cells_by_level, min_level)


class RiskAnalystNode(Executor):
    """Executor wrapper around :class:`RiskAnalystAgent`."""

    def __init__(
        self,
        llm_factory: LlmClientFactory,
        *,
        min_level: str = "None",
        evidenze: EvidenzeSettings | None = None,
        clients: Callable[[], Clients] | None = None,
    ) -> None:
        super().__init__(name="RiskAnalyst")
        client = llm_factory.create("RiskAnalyst")
        # L'agente di sempre: con gli strumenti spenti è l'unico, con gli
        # strumenti accesi è il ripiego se il loro percorso si rompe.
        self._agent = RiskAnalystAgent(client)
        # Gli strumenti (fase 2 di #781): l'analista sceglie le letture da sé
        # se il fornitore sa chiamare strumenti, altrimenti torna al piano.
        self._agent_strumenti: RiskAnalystAgent | None = None
        if evidenze is not None and evidenze.strumenti:
            self._agent_strumenti = RiskAnalystAgent(
                client,
                use_tools=True,
                tool_limits=evidenze.limiti_strumenti(),
                tools=evidenze.tabella_strumenti(),
                clients=clients,
                max_distance_km=evidenze.strumenti_distanza_km,
            )
        self._min_level = min_level
        # Le evidenze delle librerie (#781), lette da limen-core con le loro
        # funzioni Python; ``clients`` solo per i test.
        self._evidenze_conf = evidenze
        self._clients = clients

    @staticmethod
    def _celle(ctx: MonitoringContext) -> list[Cell]:
        """Le celle in testa che hanno un centroide, nell'ordine del motore."""
        if ctx.assessment is None:
            return []
        return [
            Cell(c.cell_id, *ctx.cell_centroids[c.cell_id])
            for c in ctx.assessment.top_cells
            if c.cell_id in ctx.cell_centroids
        ]

    async def _analisi(self, ctx: MonitoringContext) -> AnalystRun:
        """L'analisi e come è stata fatta.

        Le letture del piano (fase 1) passano come funzione: con gli strumenti
        accesi si fanno solo se il percorso con gli strumenti non risponde.
        """
        assert ctx.assessment is not None

        async def piano() -> Gathered:
            return await self._evidenze(ctx)

        if self._agent_strumenti is not None:
            try:
                return await self._agent_strumenti.analyse_traced(
                    ctx.assessment,
                    piano,
                    cells=self._celle(ctx),
                    at=ctx.valuation_time,
                    bbox=ctx.bbox,
                )
            except Exception as exc:
                # Il nodo non è autoritativo: un guasto degli strumenti (un
                # client di libreria che non si apre) non ferma il flusso.
                log.warning(
                    "workflow.risk_analyst.strumenti_errore",
                    aoi_id=ctx.aoi_id,
                    errore=type(exc).__name__,
                )
        return await self._agent.analyse_traced(ctx.assessment, piano)

    async def _evidenze(self, ctx: MonitoringContext) -> Gathered:
        """Le letture del piano e quelle non riuscite, che l'analista legge come non lette."""
        conf = self._evidenze_conf
        if conf is None or not conf.enabled or ctx.assessment is None:
            return Gathered(evidence=[], missing=[])
        celle = self._celle(ctx)
        hazard = ctx.hazard_type.value
        asks = plan(
            hazard,
            celle,
            at=ctx.valuation_time,
            bbox=ctx.bbox,
            steps=conf.piano.get(hazard),
        )
        letto = await gather_report(
            asks,
            clients=self._clients() if self._clients is not None else None,
            timeout_s=conf.timeout_s,
            budget_s=conf.budget_s,
        )
        log.info(
            "workflow.risk_analyst.evidenze",
            aoi_id=ctx.aoi_id,
            letture=len(asks),
            evidenze=len(letto.evidence),
            non_lette=len(letto.missing),
        )
        return letto

    @handler
    async def run(self, ctx: MonitoringContext) -> MonitoringContext:
        if ctx.assessment is None:
            log.warning("workflow.risk_analyst.skip", reason="no assessment in ctx")
            return ctx
        if not _llm_worthwhile(ctx, self._min_level):
            log.info("workflow.risk_analyst.skip", reason="below_min_level", aoi_id=ctx.aoi_id)
            return ctx
        run = await self._analisi(ctx)
        analysis, evidenze = run.analysis, run.evidence
        if fuori := list(run.ungrounded):
            # Il controllo di fedeltà dell'analisi: un numero nelle anomalie
            # che non sta né nel riassunto né nelle evidenze (quelle del piano
            # o quelle lette dagli strumenti). Non si corregge: si dice.
            log.warning("risk_analyst.numeri_non_fondati", aoi_id=ctx.aoi_id, numeri=fuori)
        notes = dict(ctx.notes)
        if self._agent_strumenti is not None:
            # Come è andata con gli strumenti: il percorso, perché si è tornati
            # al piano, quante chiamate. Senza chiavi né prompt.
            notes["analista"] = {
                "percorso": run.path,
                "ripiego": run.fallback_reason[:200] if run.fallback_reason else None,
                "chiamate_strumenti": run.tool_calls,
                "errori_strumenti": run.tool_errors,
            }
            log.info(
                "workflow.risk_analyst.percorso",
                aoi_id=ctx.aoi_id,
                percorso=run.path,
                ripiego=notes["analista"]["ripiego"],
                chiamate=run.tool_calls,
                errori=run.tool_errors,
            )
        from limen.core.models.context import RiskAnalysisDTO

        analysis_dto = RiskAnalysisDTO.model_validate(analysis.model_dump())
        log.info(
            "workflow.risk_analyst.done",
            driver=analysis_dto.driver,
            attention_window_hours=analysis_dto.attention_window_hours,
            confidence=analysis_dto.confidence,
            anomalies=len(analysis_dto.anomalies),
        )
        updated = ctx.assessment.model_copy(update={"analysis": analysis_dto})
        if evidenze:
            # Quali fonti l'analista ha letto, senza le risposte: la traccia.
            notes["evidenze"] = [
                {"fonte": e.source, "lettura": e.reading, "argomenti": dict(e.arguments)}
                for e in evidenze
            ]
        if run.missing:
            # E quelle chieste e non lette, con il perché: una fonte muta non
            # è una fonte che non ha trovato niente (limen-core #19).
            notes["evidenze_non_lette"] = [
                {"fonte": m.source, "lettura": m.reading, "cella": m.cell, "perche": m.why}
                for m in run.missing
            ]
        if notes == ctx.notes:
            return ctx.with_update(assessment=updated)
        return ctx.with_update(assessment=updated, notes=notes)


class BriefingNode(Executor):
    """Executor wrapper around :class:`BriefingAgent`."""

    def __init__(
        self,
        llm_factory: LlmClientFactory,
        *,
        grounding: GroundingService | None = None,
        min_level: str = "None",
    ) -> None:
        super().__init__(name="Briefing")
        self._agent = BriefingAgent(llm_factory.create("Briefing"), grounding=grounding)
        self._min_level = min_level

    @handler
    async def run(self, ctx: MonitoringContext) -> MonitoringContext:
        if ctx.assessment is None:
            log.warning("workflow.briefing.skip", reason="no assessment in ctx")
            return ctx
        if not _llm_worthwhile(ctx, self._min_level):
            log.info("workflow.briefing.skip", reason="below_min_level", aoi_id=ctx.aoi_id)
            return ctx
        # The Briefing prompt reads the (possibly missing) RiskAnalyst output.
        # We map the DTO back to the strict RiskAnalysis model when present.
        from limen.agents.chat_agents.risk_analyst import RiskAnalysis

        analysis = (
            RiskAnalysis.model_validate(ctx.assessment.analysis.model_dump())
            if ctx.assessment.analysis is not None
            else None
        )
        text = await self._agent.brief(ctx.assessment, analysis=analysis)
        log.info("workflow.briefing.done", chars=len(text))
        updated = ctx.assessment.model_copy(update={"briefing_it": text})
        return ctx.with_update(assessment=updated)


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------
#: Le tre cadenze (#78). Non un flag booleano "con o senza LLM": i tre
#: profili differiscono per *quali passi* eseguono, e un nome dice quale
#: cadenza li ha chiesti.
#:
#: * ``hourly``   — solo V1: niente LLM, niente shadow. È il percorso che deve
#:   stare dentro il tick, e la misura del passo 1 dice perché: due nodi
#:   dichiarati non autoritativi consumavano il 90% dei 156 s di una regione.
#: * ``nightly``  — champion + challenger con SHAP su tutte le celle, senza
#:   persistenza operativa né allerte: il notturno misura, non opera.
#: * ``forecast`` — il percorso previsionale esistente, invariato.
WorkflowProfile = Literal["hourly", "nightly", "forecast"]


def build_hazard_workflow(
    hazard: HazardType = DEFAULT_HAZARD,
    deps: WorkflowDeps | None = None,
    *,
    cell_limit: int | None = None,
    profile: WorkflowProfile = "forecast",
) -> Workflow:
    """Assemble the sequential workflow for one hazard.

    Two kinds of step. **Shared** ones fetch the state of the territory —
    rain, seismicity, fire hotspots, in-situ sensors, river discharge — and
    say nothing about any particular danger. **Hazard-specific** ones read
    that state through the hazard's own thresholds and engine, and write rows
    tagged with it: StaticFactors, RiskScoring, EscalationGate, PersistResult,
    AlertDispatch.

    The shared steps are *identified* here but still **run once per (hazard,
    AOI)**, because this builds one self-contained workflow per hazard. With a
    single hazard enabled that is exactly today's behaviour; with two, the
    meteo and GloFAS fetches happen twice. Hoisting them means splitting the
    pipeline into a territory prefix and per-hazard tails, which changes this
    function's contract and the sweep's shape — deliberately left out of Fase
    1 rather than half-done, and worth doing before a second hazard is
    actually enabled.

    ``cell_limit`` is exposed mainly for tests / smoke runs where scoring 60k
    cells per AOI would be wasteful.

    ``profile`` sceglie la cadenza (#78). Il default resta ``forecast`` — cioè
    il comportamento di prima — perché cambiarlo silenziosamente toglierebbe la
    narrativa a ogni chiamante esistente: `monitor-once`, MCP, i test. Lo
    sweep orario lo passa esplicito.
    """
    deps = deps or WorkflowDeps(
        llm_factory=_default_factory(),
        settings=get_settings(),
    )
    settings = deps.settings

    # Everything that can make a hazard unscorable, checked once and up front:
    # no engine registered, an engine whose breakdown the executors cannot
    # read, or a missing thresholds YAML. The alternative is discovering it as
    # a FileNotFoundError or an AttributeError deep inside the sweep.
    check_scorable(hazard)

    # Resolved once per workflow, not per cell: for the ML engine this is the
    # MLflow round trip.
    champion = deps.scoring_engine or resolve_scoring_engine(settings=settings, hazard=hazard)
    challenger = deps.challenger_engine
    # Lo shadow gira **solo di notte** (#78). `ScoringMode.SHADOW` continua a
    # significare "il challenger è configurato", ma nell'orario non entra:
    # LightGBM più SHAP per cella ogni ora è il costo di un modello che il
    # verdetto shadow dà già per non promuovibile con queste feature.
    if challenger is None and settings.scoring.mode is ScoringMode.SHADOW:
        challenger = resolve_challenger(settings=settings, hazard=hazard)
    if profile == "hourly":
        challenger = None

    name = f"limen-{hazard.value}-v1"
    builder = (
        WorkflowBuilder(name)
        .add(AreaResolverExecutor(cell_limit=cell_limit))
        .add(StaticFactorsExecutor(hazard=hazard))
        .add(
            MeteoFetchExecutor(
                rain_node_deg=settings.meteo_rain_node_deg,
                merging=_merging_per_frane(hazard, settings),
            )
        )
        .add(SeismicCheckExecutor())
        .add(FireCheckExecutor(min_hotspots=settings.firms.min_hotspots))
    )
    # IoT branch — conditional on the settings toggle. The shim's
    # add_if reads the predicate against the context at run time, so we
    # use a closure over the *runtime* enable_insitu flag stored in the
    # context (the AreaResolver doesn't set it, so we project the
    # settings value through `with_update`).
    sensor = SensorFetchExecutor(max_age=timedelta(minutes=settings.iot.max_age_minutes))
    builder = builder.add_if(lambda ctx: bool(getattr(ctx, "enable_insitu", False)), sensor)

    # Pioggia prevista + portata GloFAS + mareggiata. Per le frane sono un
    # contributo opzionale al componente H (issue #8, off ⇒ punteggi
    # byte-identici a V1); per l'**alluvione** sono i due trigger, quindi lì
    # lo step non è negoziabile: senza, ogni cella uscirebbe a zero e la
    # previsione sarebbe vuota in silenzio — lo stesso difetto che l'incendio
    # aveva con la catena FWI mancante nello sweep previsionale.
    if settings.enable_flood_forecast or hazard is HazardType.FLOOD:
        builder = builder.add(_flood_signals_step(hazard))
    # La pioggia già caduta (#199), solo qui e non nella previsione per
    # cella: a +24 h la finestra non contiene più le ore che il radar ha
    # misurato.
    if hazard is HazardType.FLOOD and (observed := _observed_rain_step()) is not None:
        builder = builder.add(observed)

    # Hazard-specific input step (#62): the recursive FWI codes have to be
    # advanced and persisted before anything can score a fire. Only in the
    # wildfire pipeline — stepping the chain during a landslide sweep would
    # spend a write per node per tick on numbers nobody reads.
    if hazard is HazardType.WILDFIRE:
        builder = builder.add(FwiUpdateExecutor())

    builder = builder.add(RiskScoringExecutor(engine=champion, hazard=hazard))
    if challenger is not None:
        # The shadow executor runs AFTER the champion has computed
        # cell_results — it sees the same bundles but never touches the
        # authoritative state. Persisting to model_runs is best-effort.
        builder = builder.add(ShadowChallengerExecutor(challenger, hazard=hazard))
    builder = builder.add(EscalationGateExecutor(hazard=hazard))
    # I due nodi LLM solo dove esiste un prompt per il pericolo. I prompt sono
    # scritti per una minaccia precisa — quello del briefing si apre con
    # "spiega il rischio frane" e l'enum `driver` del RiskAnalyst elenca solo
    # cause di dissesto — quindi girarli su un incendio dà una persona da
    # frane che racconta un incendio: a volte ci azzecca, a volte spiega una
    # soglia pluviale mai calcolata. Nessuna prosa è meglio di prosa
    # sbagliata, e punteggi, alert e mappa non ne dipendono.
    # Nell'orario nessun nodo LLM: il briefing arriva dopo, in asincrono, sulle
    # righe già persistite. Non è una degradazione — è dove il tempo era
    # finito: 102 s di RiskAnalyst e 38 di Briefing sui 156 di una regione,
    # contro 0,88 s di scoring.
    if deps.llm_factory is None:
        log.info("workflow.narrative.skipped", hazard=hazard.value, reason="no model")
    elif has_narrative(hazard) and profile not in ("hourly", "nightly"):
        builder = builder.add(
            RiskAnalystNode(
                deps.llm_factory,
                min_level=settings.llm.briefing_min_level,
                evidenze=settings.evidenze,
            )
        ).add(
            BriefingNode(
                deps.llm_factory,
                grounding=deps.grounding_service,
                min_level=settings.llm.briefing_min_level,
            )
        )
    elif profile in ("hourly", "nightly"):
        # Il notturno non persiste: la prosa verrebbe buttata.
        log.info("workflow.narrative.skipped", hazard=hazard.value, reason=f"{profile} profile")
    else:
        log.info("workflow.narrative.skipped", hazard=hazard.value, reason="no prompt")
    # Il notturno misura, non opera: niente riga in `risk_assessments` e
    # nessuna allerta. Le sue uscite stanno in `model_runs`, che è ciò che il
    # confronto champion-challenger legge. Persistere anche lui darebbe alla
    # mappa due valutazioni dello stesso giorno con la stessa dignità, e
    # dispacciare allerte alle due di notte su un modello non promosso sarebbe
    # peggio ancora.
    if profile != "nightly":
        builder = builder.add(PersistResultExecutor(hazard=hazard)).add(
            AlertDispatchExecutor(deps.notification_dispatcher, hazard=hazard)
        )
    log.info(
        "workflow.built",
        name=name,
        hazard=hazard.value,
        profile=profile,
        steps=builder.build().step_count,
        enable_insitu=settings.enable_insitu,
        llm_provider=deps.llm_factory.provider if deps.llm_factory else None,
        scoring_engine=type(champion).__name__,
        scoring_mode=settings.scoring.mode.value,
        narrative=has_narrative(hazard),
        challenger=type(challenger).__name__ if challenger is not None else None,
        kg_enabled=settings.kg.enabled,
    )
    return builder.build()


def _flood_signals_step(hazard: HazardType) -> FloodForecastFetchExecutor:
    """Lo step dei segnali idrologici, tarato sul pericolo che lo consuma.

    Per l'alluvione la finestra di accumulo è quella che la sua soglia
    intensità-durata dichiara: prendere 72 h di pioggia e confrontarla con
    una soglia calibrata su 24 h farebbe scattare il trigger su un autunno
    normale. Vale lo stesso per il ramo fluviale (#108): il rapporto è
    tarato contro un percentile preciso della storia del nodo, quindi il
    percentile va letto dalla stessa configurazione delle soglie, o la
    misura e il metro divergono al primo ritocco. Per le frane resta il
    default storico, perché cambiarlo sposterebbe i numeri del campione V1.
    """
    if hazard is not HazardType.FLOOD:
        return FloodForecastFetchExecutor()

    from limen.core.scoring.regional_thresholds import (
        FloodThresholds,
        load_hazard_thresholds,
    )

    loaded = load_hazard_thresholds(HazardType.FLOOD)
    if not isinstance(loaded, FloodThresholds):
        return FloodForecastFetchExecutor(per_node=True)
    observed = loaded.pluvial.observed
    return FloodForecastFetchExecutor(
        horizon_hours=loaded.pluvial.window_hours,
        per_node=True,
        reference_percentile=loaded.fluvial.reference_percentile,
        reference_window_days=loaded.fluvial.reference_window_days,
        observed_hours=observed.hours if observed is not None else 0,
    )


def _merging_per_frane(hazard: HazardType, settings: Settings) -> MergingArchive | None:
    """L'archivio «Merging» per le ore passate delle frane (#360), se acceso.

    Solo le frane: alluvione e incendio leggono la pioggia per altre vie, e
    la serie per nodo non entra nei loro motori.
    """
    if hazard is not HazardType.LANDSLIDE or not settings.radar_archive.per_frane:
        return None
    return MergingArchive(Path(settings.radar_archive.cartella))


def _observed_rain_step() -> ObservedRainExecutor | None:
    """Lo step del radar, se `flood.yaml` lo chiede."""
    from limen.core.scoring.regional_thresholds import (
        FloodThresholds,
        load_hazard_thresholds,
    )

    loaded = load_hazard_thresholds(HazardType.FLOOD)
    if not isinstance(loaded, FloodThresholds) or loaded.pluvial.observed is None:
        return None
    oss = loaded.pluvial.observed
    return ObservedRainExecutor(
        hours=oss.hours,
        max_age_minutes=oss.max_age_minutes,
        max_step_mm=oss.max_step_mm,
        blind=oss.blind,
        rarity=oss.rarity is not None,
        nowcast=oss.nowcast,
    )


def build_landslide_workflow(
    deps: WorkflowDeps | None = None,
    *,
    cell_limit: int | None = None,
    profile: WorkflowProfile = "forecast",
) -> Workflow:
    """Landslide workflow. Thin alias kept for the existing call sites."""
    return build_hazard_workflow(DEFAULT_HAZARD, deps, cell_limit=cell_limit, profile=profile)


def _default_factory() -> LlmClientFactory:
    """Late-bind to keep test imports independent of LLM env state."""
    from limen.agents.llm_factory.resolver import resolve_llm_factory

    return resolve_llm_factory()
