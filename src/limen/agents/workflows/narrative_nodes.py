"""I due nodi LLM del workflow, RiskAnalyst e Briefing, come executor.

Separati da `main_workflow` perché li costruisce solo chi ha un modello:
`build_hazard_workflow` li importa dentro il ramo che li aggiunge, così
`limen-core` (senza fabbrica LLM) non carica l'AI nemmeno di passaggio.
Restano **non autoritativi**: annotano il breakdown già calcolato.
"""

from __future__ import annotations

from collections.abc import Callable

from limen_core.evidence import Cell, Clients, Gathered, gather_report, plan

from limen.agents.chat_agents.briefing import BriefingAgent
from limen.agents.chat_agents.risk_analyst import AnalystRun, RiskAnalystAgent
from limen.agents.grounding.service import GroundingService
from limen.agents.llm_factory.base import LlmClientFactory
from limen.agents.workflow_runtime.executor import Executor, handler
from limen.config.settings import EvidenzeSettings
from limen.core.levels import level_reached
from limen.core.logging import get_logger
from limen.core.models.context import MonitoringContext

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# LLM nodes wrapped as executors
# ---------------------------------------------------------------------------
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
