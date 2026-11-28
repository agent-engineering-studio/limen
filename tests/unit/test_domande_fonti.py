"""Le domande per pericolo ai server MCP e l'analista che le usa (#781)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from mcp.server.mcpserver import MCPServer

from limen.agents.chat_agents.risk_analyst import RiskAnalysis, numeri_non_fondati
from limen.agents.domande_fonti import DOMANDE_PREDEFINITE, modelli_per, prepara_domande
from limen.agents.fonti_mcp import Domanda, Evidenza, Fonti, ServerMcp, chiamata_in_processo
from limen.agents.llm_factory.stub import StubLlmClientFactory
from limen.agents.workflows.main_workflow import RiskAnalystNode
from limen.core.models.context import AggregateAssessment, MonitoringContext
from limen.core.models.risk import RiskLevel
from tests.factories import landslide_record

T = datetime(2026, 11, 20, 6, tzinfo=UTC)


def _ctx(*, bbox: bool = True, celle: int = 4) -> MonitoringContext:
    ids = [f"c{i}" for i in range(celle)]
    top = [landslide_record(c, score=0.9 - i / 10, level=RiskLevel.High) for i, c in enumerate(ids)]
    return MonitoringContext(
        aoi_id="aoi",
        valuation_time=T,
        bbox=(15.0, 38.0, 16.0, 39.0) if bbox else None,
        cell_centroids={c: (15.0 + i / 10, 38.5) for i, c in enumerate(ids) if c != "c1"},
        assessment=AggregateAssessment(
            aoi_id="aoi",
            model_version="v",
            valuation_time=T,
            n_cells=celle,
            cells_high_or_above=celle,
            cells_by_level={"High": celle},
            top_cells=top,
        ),
    )


def test_cell_questions_take_the_top_cells_with_a_centroid_and_typed_values() -> None:
    modelli = [
        {
            "server": "s",
            "strumento": "t",
            "argomenti": {"lon": "{lon}", "lat": "{lat}", "h": 24, "id": "cella {cell_id}"},
            "celle": 2,
        }
    ]
    domande = prepara_domande(modelli, _ctx())
    # c1 has no centroid: the first two with one are c0 and c2.
    assert domande == [
        Domanda("s", "t", {"lon": 15.0, "lat": 38.5, "h": 24, "id": "cella c0"}),
        Domanda("s", "t", {"lon": 15.2, "lat": 38.5, "h": 24, "id": "cella c2"}),
    ]


def test_area_questions_and_time_placeholders() -> None:
    modelli = [
        {
            "server": "s",
            "strumento": "t",
            "argomenti": {
                "bbox": ["{ovest}", "{sud}", "{est}", "{nord}"],
                "anno": "{anno}",
                "da": "{inizio_30g}",
                "giorno": "{giorno}",
            },
            "celle": 0,
        }
    ]
    [d] = prepara_domande(modelli, _ctx())
    assert d.argomenti == {
        "bbox": [15.0, 38.0, 16.0, 39.0],
        "anno": 2026,
        "da": "2026-10-21T06:00:00+00:00",
        "giorno": "2026-11-20",
    }


def test_a_question_missing_a_placeholder_does_not_start() -> None:
    modelli = [{"server": "s", "strumento": "t", "argomenti": {"w": "{ovest}"}, "celle": 0}]
    assert prepara_domande(modelli, _ctx(bbox=False)) == []
    assert (
        prepara_domande(
            [{"server": "s", "strumento": "t", "argomenti": {"x": "a{nessuno}"}, "celle": 0}],
            _ctx(),
        )
        == []
    )


def test_defaults_cover_every_hazard_and_config_replaces_them() -> None:
    assert set(DOMANDE_PREDEFINITE) == {"landslide", "flood", "wildfire"}
    for hazard, modelli in DOMANDE_PREDEFINITE.items():
        assert prepara_domande(modelli, _ctx()), hazard
    propri = [{"server": "x", "strumento": "y", "celle": 0}]
    assert modelli_per("flood", {"flood": propri}) == propri
    assert modelli_per("landslide", {"flood": propri}) == DOMANDE_PREDEFINITE["landslide"]
    assert modelli_per("ignoto", {}) == []


def test_numbers_in_anomalies_must_come_from_the_summary_or_the_evidence() -> None:
    assessment = _ctx().assessment
    assert assessment is not None
    analysis = RiskAnalysis(
        driver="meteo_trigger",
        anomalies=["pioggia radar 48.6 mm (dpc_radar)", "frane censite 17 entro 1 km"],
        attention_window_hours=24,
        confidence=0.6,
    )
    ev = Evidenza("dpc_radar", "rain_at", {"hours": 24}, {"mm": 48.6})
    assert numeri_non_fondati(analysis, assessment, [ev]) == ["17"]
    assert "48.6" in numeri_non_fondati(analysis, assessment)


def _radar() -> MCPServer[Any]:
    server: MCPServer[Any] = MCPServer(name="dpc_radar")

    @server.tool()
    def rain_at(lon: float, lat: float, hours: int = 1) -> dict[str, Any]:
        return {"mm": 31.4, "hours": hours}

    return server


async def test_the_node_asks_the_sources_and_leaves_a_trace() -> None:
    factory = StubLlmClientFactory()
    node = RiskAnalystNode(
        factory,
        fonti=lambda: Fonti(
            [ServerMcp("dpc_radar", url="http://127.0.0.1:1/mcp", attribuzione="DPC, CC-BY-SA")],
            chiamante=chiamata_in_processo({"dpc_radar": _radar()}),
        ),
        domande={
            "landslide": [
                {
                    "server": "dpc_radar",
                    "strumento": "rain_at",
                    "argomenti": {"lon": "{lon}", "lat": "{lat}", "hours": 24},
                    "celle": 1,
                },
                {"server": "assente", "strumento": "x", "celle": 0},
            ]
        },
    )
    out = await node.run(_ctx())
    assert out.assessment is not None and out.assessment.analysis is not None
    messaggio = factory.create("RiskAnalyst").calls[0][-1].content  # type: ignore[attr-defined]
    assert '[DPC, CC-BY-SA]: {"mm":31.4,"hours":24}' in messaggio
    assert out.notes["evidenze_mcp"] == [
        {
            "fonte": "dpc_radar",
            "strumento": "rain_at",
            "argomenti": {"lon": 15.0, "lat": 38.5, "hours": 24},
        }
    ]


async def test_without_sources_the_node_is_unchanged() -> None:
    con, senza = StubLlmClientFactory(), StubLlmClientFactory()
    await RiskAnalystNode(con, fonti=lambda: None).run(_ctx())
    out = await RiskAnalystNode(senza).run(_ctx())
    assert "evidenze_mcp" not in out.notes
    assert json.dumps([m.content for m in con.create("RiskAnalyst").calls[0]]) == json.dumps(  # type: ignore[attr-defined]
        [m.content for m in senza.create("RiskAnalyst").calls[0]]  # type: ignore[attr-defined]
    )
