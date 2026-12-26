"""V2 — ShadowChallengerExecutor never mutates authoritative state."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from limen.agents.executors.shadow_challenger import ShadowChallengerExecutor
from limen.core.models.context import MonitoringContext
from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    CellFeatureBundle,
    ComponentBreakdown,
    MeteoBreakdown,
    RainfallSample,
    RiskLevel,
    RiskScore,
    StaticBreakdown,
    StaticFactors,
)
from limen.core.scoring.base import ScoringEngine
from tests.factories import landslide_record


class _StubChallenger(ScoringEngine[ComponentBreakdown]):
    """Returns a deterministic RiskScore for any bundle.

    Eredita dal Protocol invece di soddisfarlo per struttura: così prende il
    `score_many` di default (#76) e non va aggiornato ogni volta che il
    contratto cresce — che è quello che è successo aggiungendolo.
    """

    model_uri = "test://challenger"
    model_version = "v0"

    def score(self, bundle: CellFeatureBundle) -> RiskScore:
        return RiskScore(
            score=0.42,
            level=RiskLevel.Moderate,
            breakdown=ComponentBreakdown(
                s=0.4,
                m=0.4,
                e=0.0,
                f=0.0,
                h=0.0,
                static_terms=StaticBreakdown(
                    susc_ispra=0.5, iffi_density=0.0, slope=0.0, pai=0.0, litho_weight=0.0
                ),
                meteo_terms=MeteoBreakdown(
                    caine_excess=0.0, caine_norm=0.0, api_factor=0.5, soil_factor=0.5
                ),
            ),
            model_version="v0",
        )


@pytest.mark.asyncio
async def test_shadow_no_op_without_challenger() -> None:
    executor = ShadowChallengerExecutor(challenger=None)
    ctx = MonitoringContext(aoi_id="x", valuation_time=datetime(2026, 1, 1, tzinfo=UTC))
    out = await executor.run(ctx)
    assert out is ctx


@pytest.mark.asyncio
async def test_shadow_does_not_mutate_cell_results(monkeypatch: pytest.MonkeyPatch) -> None:
    """The executor MUST return the context with cell_results untouched."""
    # Stub the model_runs repo so we don't need a real DB.
    inserted: list[Any] = []

    async def _insert_many(rows: Any) -> int:
        inserted.extend(rows)
        return len(rows)

    import limen.agents.executors.shadow_challenger as mod

    monkeypatch.setattr(mod, "insert_model_runs", _insert_many)

    executor = ShadowChallengerExecutor(_StubChallenger())
    initial_records = [
        landslide_record(
            "c-1",
            score=0.7,
            level=RiskLevel.High,
            s=0.4,
            m=0.4,
            static_terms=StaticBreakdown(
                susc_ispra=0.4, iffi_density=0.0, slope=0.5, pai=0.3, litho_weight=0.1
            ),
            meteo_terms=MeteoBreakdown(
                caine_excess=0.2, caine_norm=0.3, api_factor=0.4, soil_factor=0.5
            ),
        )
    ]
    ctx = MonitoringContext(
        aoi_id="aoi-shadow",
        valuation_time=datetime(2026, 1, 1, tzinfo=UTC),
        cell_ids=("c-1",),
        cell_results=initial_records,
        static_by_cell={"c-1": StaticFactors(cell_id="c-1", slope_deg=12.0)},
        # Una pioggia letta: senza, il campione direbbe «non misurato» e lo
        # sfidante salterebbe la cella (#712).
        meteo_samples=(
            RainfallSample(timestamp=datetime(2026, 1, 1, tzinfo=UTC), precipitation_mm=0.0),
        ),
    )

    out = await executor.run(ctx)

    # 1. Cell results unchanged — the champion's authoritative output.
    assert out.cell_results == initial_records
    # 2. Challenger predictions persisted, tagged as challenger role.
    assert len(inserted) == 1
    assert inserted[0].role == "challenger"
    assert inserted[0].probability == pytest.approx(0.42)
    assert inserted[0].model_uri == "test://challenger"


@pytest.mark.asyncio
async def test_shadow_survives_persistence_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failing insert MUST not abort the workflow."""

    async def _broken(_rows: Any) -> int:
        raise RuntimeError("DB exploded")

    import limen.agents.executors.shadow_challenger as mod

    monkeypatch.setattr(mod, "insert_model_runs", _broken)

    executor = ShadowChallengerExecutor(_StubChallenger())
    ctx = MonitoringContext(
        aoi_id="aoi",
        valuation_time=datetime(2026, 1, 1, tzinfo=UTC),
        cell_ids=("c-1",),
    )
    out = await executor.run(ctx)  # MUST NOT raise
    assert out is ctx or out == ctx


@pytest.mark.asyncio
async def test_wildfire_shadow_writes_its_own_hazard_and_touches_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lo shadow incendio (#68) scrive in `model_runs` con il **suo**
    `hazard_type` e lascia intatto l'output del campione.

    La riga di pericolo non è un dettaglio di etichettatura: un confronto
    campione/challenger che mescolasse due pericoli sommerebbe due domande
    diverse, e la promozione leggerebbe un numero che non significa niente.
    """
    inserted: list[Any] = []

    async def _insert_many(rows: Any) -> int:
        inserted.extend(rows)
        return len(rows)

    import limen.agents.executors.shadow_challenger as mod

    monkeypatch.setattr(mod, "insert_model_runs", _insert_many)

    executor = ShadowChallengerExecutor(_StubChallenger(), hazard=HazardType.WILDFIRE)
    initial_records = [
        landslide_record(
            "c-1",
            score=0.7,
            level=RiskLevel.High,
            s=0.4,
            m=0.4,
            static_terms=StaticBreakdown(
                susc_ispra=0.4, iffi_density=0.0, slope=0.5, pai=0.3, litho_weight=0.1
            ),
            meteo_terms=MeteoBreakdown(
                caine_excess=0.2, caine_norm=0.3, api_factor=0.4, soil_factor=0.5
            ),
        )
    ]
    ctx = MonitoringContext(
        aoi_id="aoi-shadow-fire",
        valuation_time=datetime(2026, 8, 1, tzinfo=UTC),
        cell_ids=("c-1",),
        cell_results=initial_records,
        static_by_cell={"c-1": StaticFactors(cell_id="c-1", slope_deg=12.0)},
    )

    out = await executor.run(ctx)

    assert out.cell_results == initial_records
    assert out.assessment == ctx.assessment
    assert len(inserted) == 1
    assert inserted[0].hazard_type is HazardType.WILDFIRE
    assert inserted[0].role == "challenger"
