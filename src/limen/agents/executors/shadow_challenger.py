"""Shadow-challenger executor (V2).

Runs the challenger engine over the same bundles the champion just
scored, persists the predictions to :sql:`model_runs`, and **never**
mutates ``ctx.cell_results`` or ``ctx.assessment``. The downstream
``PersistResult`` + ``AlertDispatch`` only see the champion's output.

The executor is a no-op when ``SCORING__MODE`` is not ``shadow``.
"""

from __future__ import annotations

import asyncio

from limen.agents.workflow_runtime.executor import Executor, handler
from limen.core.features.assembler import assemble_bundles, rain_not_read, trigger_cumulata
from limen.core.logging import get_logger
from limen.core.models.context import MonitoringContext
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.core.models.risk import HazardBreakdown
from limen.core.scoring.base import ScoringEngine
from limen.core.scoring.regional_thresholds import HazardThresholds, load_hazard_thresholds
from limen.core.scoring.senza_territorio import senza_territorio
from limen.data.repos.model_runs_repo import ModelRunRow
from limen.data.repos.model_runs_repo import insert_many as insert_model_runs

log = get_logger(__name__)


class ShadowChallengerExecutor(Executor):
    """Compute challenger predictions and log them — never mutate cell_results."""

    def __init__(
        self,
        challenger: ScoringEngine[HazardBreakdown] | None,
        *,
        hazard: HazardType = DEFAULT_HAZARD,
        thresholds: HazardThresholds | None = None,
    ) -> None:
        super().__init__(name="ShadowChallenger")
        self._challenger = challenger
        self._hazard = hazard
        # Dallo stesso YAML da cui la carica RiskScoringExecutor.
        self._trigger = trigger_cumulata(thresholds or load_hazard_thresholds(hazard))

    def _score_all(
        self, ctx: MonitoringContext, model_uri: str, model_version: str
    ) -> list[ModelRunRow]:
        """CPU-bound (LightGBM + SHAP per cella) — in un worker thread
        per non bloccare l'event loop condiviso con l'API."""
        challenger = self._challenger
        if challenger is None:
            return []
        # La stessa regola del campione sulle ore non misurate (#712): una
        # cella che il campione dice «non misurato» non entra in `model_runs`,
        # né nel confronto campione/sfidante né nella deriva.
        assembled = assemble_bundles(ctx, trigger=self._trigger)
        cieca = senza_territorio(self._hazard, ctx.static_by_cell)
        bundles = [b for b in assembled if not cieca and not rain_not_read(b, self._trigger)]
        if len(bundles) < len(assembled):
            log.info(
                "shadow_challenger.skipped_not_measured",
                aoi_id=ctx.aoi_id,
                cells=len(assembled) - len(bundles),
            )
        # Una `predict` per regione invece di una per cella (#76): il motore
        # ML costruisce una matrice sola, e lo SHAP lo calcola solo per le
        # prime K. Il ciclo qui sotto resta perché il *breakdown* per riga è
        # comunque per cella — è la predizione a essere vettoriale.
        scores = challenger.score_many(bundles)
        feature_row_fn = getattr(challenger, "feature_row", None)
        rows: list[ModelRunRow] = []
        for bundle, scored in zip(bundles, scores, strict=True):
            breakdown = scored.breakdown.model_dump(mode="json")
            if feature_row_fn is not None:
                # Canonical model inputs → drift monitoring compares
                # training vs live on identical keys and scales.
                breakdown["features"] = feature_row_fn(bundle)
            q90 = getattr(challenger, "conformal_q90", None)
            if q90 is not None:
                breakdown["conformal_q90"] = q90
            rows.append(
                ModelRunRow(
                    cell_id=bundle.cell_id,
                    hazard_type=self._hazard,
                    valuation_time=ctx.valuation_time,
                    aoi_id=ctx.aoi_id,
                    model_uri=model_uri,
                    model_version=model_version,
                    role="challenger",
                    probability=scored.score,
                    risk_class=scored.level.value,
                    breakdown=breakdown,
                )
            )

        return rows

    @handler
    async def run(self, ctx: MonitoringContext) -> MonitoringContext:
        if self._challenger is None:
            return ctx

        # Surface a model URI / version when the challenger is the V2
        # engine; the deterministic challenger gets a stable placeholder
        # so the model_runs table can still index by role.
        model_uri = getattr(self._challenger, "model_uri", "scoring://deterministic")
        model_version = getattr(self._challenger, "model_version", "v1-deterministic")

        rows = await asyncio.to_thread(self._score_all, ctx, model_uri, model_version)

        if rows:
            try:
                await insert_model_runs(rows)
            except Exception as exc:  # never let the shadow break the workflow
                log.warning(
                    "shadow_challenger.persist_failed",
                    error=str(exc),
                    error_type=type(exc).__name__,
                )

        log.info(
            "executor.shadow_challenger.done",
            aoi_id=ctx.aoi_id,
            cells=len(rows),
            model_uri=model_uri,
            model_version=model_version,
        )
        # Crucially: return the context UNCHANGED. The champion's
        # cell_results and assessment are the only authoritative outputs.
        return ctx
