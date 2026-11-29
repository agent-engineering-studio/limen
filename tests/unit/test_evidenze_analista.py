"""L'analista del rischio e le evidenze delle librerie, lette da limen-core (#781)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from limen_core.evidence import Evidence

from limen.agents.chat_agents.risk_analyst import RiskAnalysis, numeri_non_fondati
from limen.agents.llm_factory.stub import StubLlmClientFactory
from limen.agents.workflows.main_workflow import RiskAnalystNode
from limen.config.settings import EvidenzeSettings, Settings
from limen.core.models.context import AggregateAssessment, MonitoringContext
from limen.core.models.risk import RiskLevel
from tests.factories import landslide_record

T = datetime(2026, 11, 20, 6, tzinfo=UTC)


def _ctx() -> MonitoringContext:
    ids = ["c0", "c1", "c2"]
    top = [landslide_record(c, score=0.9 - i / 10, level=RiskLevel.High) for i, c in enumerate(ids)]
    return MonitoringContext(
        aoi_id="aoi",
        valuation_time=T,
        bbox=(15.0, 38.0, 16.0, 39.0),
        cell_centroids={"c0": (15.1, 38.5), "c2": (15.3, 38.5)},
        assessment=AggregateAssessment(
            aoi_id="aoi",
            model_version="v",
            valuation_time=T,
            n_cells=3,
            cells_high_or_above=3,
            cells_by_level={"High": 3},
            top_cells=top,
        ),
    )


def test_evidence_is_off_by_default_and_reads_a_plan() -> None:
    assert Settings().evidenze.enabled is False
    conf = Settings.model_validate(
        {"evidenze": {"enabled": True, "piano": {"flood": [["radar_rain", 2, {"hours": 6}]]}}}
    ).evidenze
    assert conf.piano == {"flood": [("radar_rain", 2, {"hours": 6})]}


def test_numbers_in_anomalies_must_come_from_the_summary_or_the_evidence() -> None:
    assessment = _ctx().assessment
    assert assessment is not None
    analysis = RiskAnalysis(
        driver="meteo_trigger",
        anomalies=["pioggia radar 48.6 mm (dpc_radar)", "frane censite 17 entro 1 km"],
        attention_window_hours=24,
        confidence=0.6,
    )
    ev = Evidence("dpc_radar", "radar_rain", {"hours": 24}, {"mm": 48.6})
    assert numeri_non_fondati(analysis, assessment, [ev]) == ["17"]


async def test_the_node_reads_the_libraries_and_leaves_a_trace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dpc_radar import facts

    asked: list[tuple[float, float, int]] = []

    async def rain_at(self: Any, lon: float, lat: float, hours: int = 1) -> dict[str, Any]:
        asked.append((lon, lat, hours))
        return {"mm": 31.4, "hours": hours}

    monkeypatch.setattr(facts.Facts, "rain_at", rain_at)

    class _Radar:
        async def __aenter__(self) -> _Radar:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

    from limen_core.evidence import Clients

    factory = StubLlmClientFactory()
    node = RiskAnalystNode(
        factory,
        evidenze=EvidenzeSettings(enabled=True, piano={"landslide": [("radar_rain", 2, {})]}),
        clients=lambda: Clients(radar=_Radar),
    )
    out = await node.run(_ctx())
    # c1 has no centroid: the two cells read are c0 and c2.
    assert asked == [(15.1, 38.5, 24), (15.3, 38.5, 24)]
    message = factory.create("RiskAnalyst").calls[0][-1].content  # type: ignore[attr-defined]
    assert "<evidence>" in message
    assert '{"mm":31.4,"hours":24}' in message
    assert out.notes["evidenze"][0] == {
        "fonte": "dpc_radar",
        "lettura": "radar_rain",
        "argomenti": {"lon": 15.1, "lat": 38.5, "hours": 24},
    }


async def test_without_evidence_the_node_is_unchanged() -> None:
    off, none = StubLlmClientFactory(), StubLlmClientFactory()
    await RiskAnalystNode(off, evidenze=EvidenzeSettings(enabled=False)).run(_ctx())
    out = await RiskAnalystNode(none).run(_ctx())
    assert "evidenze" not in out.notes

    def sent(f: StubLlmClientFactory) -> str:
        calls = f.create("RiskAnalyst").calls  # type: ignore[attr-defined]
        return json.dumps([m.content for m in calls[0]])

    assert sent(off) == sent(none)
