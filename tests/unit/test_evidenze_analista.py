"""L'analista del rischio e le evidenze delle librerie, lette da limen-core (#781)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from limen_core.evidence import Evidence

from limen.agents.chat_agents.risk_analyst import RiskAnalysis, numeri_non_fondati
from limen.agents.llm_factory.stub import StubLlmClientFactory
from limen.agents.workflows.narrative_nodes import RiskAnalystNode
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


async def test_una_lettura_non_riuscita_si_dice(monkeypatch: pytest.MonkeyPatch) -> None:
    # gather_report (limen-core 0.15): una fonte muta arriva all'analista come
    # NOT READ, e resta nella traccia; non si confonde con «niente pioggia».
    from dpc_radar import facts
    from limen_core.evidence import Clients

    async def rain_at(self: Any, lon: float, lat: float, hours: int = 1) -> dict[str, Any]:
        if lon > 15.2:
            raise RuntimeError("radar giù")
        return {"mm": 31.4, "hours": hours}

    monkeypatch.setattr(facts.Facts, "rain_at", rain_at)

    class _Radar:
        async def __aenter__(self) -> _Radar:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

    factory = StubLlmClientFactory()
    node = RiskAnalystNode(
        factory,
        evidenze=EvidenzeSettings(enabled=True, piano={"landslide": [("radar_rain", 2, {})]}),
        clients=lambda: Clients(radar=_Radar),
    )
    out = await node.run(_ctx())
    message = factory.create("RiskAnalyst").calls[0][-1].content  # type: ignore[attr-defined]
    assert '{"mm":31.4,"hours":24}' in message
    assert "dpc_radar.radar_rain(cell c2): NOT READ" in message
    assert out.notes["evidenze_non_lette"] == [
        {"fonte": "dpc_radar", "lettura": "radar_rain", "cella": "c2", "perche": "failed"}
    ]


async def test_without_evidence_the_node_is_unchanged() -> None:
    off, none = StubLlmClientFactory(), StubLlmClientFactory()
    await RiskAnalystNode(off, evidenze=EvidenzeSettings(enabled=False)).run(_ctx())
    out = await RiskAnalystNode(none).run(_ctx())
    assert "evidenze" not in out.notes

    def sent(f: StubLlmClientFactory) -> str:
        calls = f.create("RiskAnalyst").calls  # type: ignore[attr-defined]
        return json.dumps([m.content for m in calls[0]])

    assert sent(off) == sent(none)


# ---------------------------------------------------------------------------
# Fase 2: l'analista sceglie le letture con gli strumenti (EVIDENZE__STRUMENTI)
# ---------------------------------------------------------------------------
_ANALISI = json.dumps(
    {
        "driver": "meteo_trigger",
        "anomalies": ["pioggia radar 31.4 mm (dpc_radar)"],
        "attention_window_hours": 24,
        "confidence": 0.7,
    }
)


class _FabbricaStrumenti:
    """Una fabbrica con un client che sa chiamare strumenti (come Anthropic o OpenAI)."""

    provider = "stub-tools"

    def __init__(self, turni: list[Any]) -> None:
        from limen_agents.llm.stub import StubToolChatClient

        self.client = StubToolChatClient(canned_turns=turni, default=_ANALISI)

    def create(self, agent_role: str) -> Any:
        return self.client


def _radar_finto(monkeypatch: pytest.MonkeyPatch) -> tuple[list[tuple[float, float, int]], Any]:
    from dpc_radar import facts
    from limen_core.evidence import Clients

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

    return asked, lambda: Clients(radar=_Radar)


def test_gli_strumenti_sono_spenti_e_si_configurano() -> None:
    conf = Settings().evidenze
    assert conf.strumenti is False
    assert conf.strumenti_per_pericolo == {}
    limiti = conf.limiti_strumenti()
    assert (limiti.max_rounds, limiti.max_tool_calls) == (3, 8)
    assert (limiti.tool_timeout_s, limiti.total_timeout_s) == (20.0, 120.0)
    acceso = Settings.model_validate(
        {
            "evidenze": {
                "strumenti": True,
                "strumenti_max_giri": 2,
                "strumenti_per_pericolo": {"landslide": ["radar_rain"]},
            }
        }
    ).evidenze
    assert acceso.limiti_strumenti().max_rounds == 2
    tabella = acceso.tabella_strumenti()
    assert tabella["landslide"] == ("radar_rain",)
    assert "flood_water" in tabella["flood"]  # i default di limen-agents per gli altri
    with pytest.raises(ValueError, match="strumenti sconosciuti"):
        EvidenzeSettings(strumenti_per_pericolo={"landslide": ["rain_everywhere"]})
    with pytest.raises(ValueError, match="pericoli sconosciuti"):
        EvidenzeSettings(strumenti_per_pericolo={"tsunami": ["radar_rain"]})


async def test_con_gli_strumenti_spenti_niente_cambia(monkeypatch: pytest.MonkeyPatch) -> None:
    # Anche con un client che sa chiamare strumenti: spenti, il nodo fa quello
    # di prima (stesso messaggio, nessuna chiamata a strumenti, nessuna traccia).
    asked, clients = _radar_finto(monkeypatch)
    piano = {"landslide": [("radar_rain", 2, {})]}
    spento = _FabbricaStrumenti([])
    prima = StubLlmClientFactory()
    out = await RiskAnalystNode(
        spento,
        evidenze=EvidenzeSettings(enabled=True, piano=piano, strumenti=False),
        clients=clients,
    ).run(_ctx())
    ref = await RiskAnalystNode(
        prima, evidenze=EvidenzeSettings(enabled=True, piano=piano), clients=clients
    ).run(_ctx())
    assert spento.client.tool_calls == []
    assert [m.content for m in spento.client.calls[0]] == [
        m.content
        for m in prima.create("RiskAnalyst").calls[0]  # type: ignore[attr-defined]
    ]
    assert "analista" not in out.notes
    assert out.notes == ref.notes
    assert len(asked) == 4  # il piano, due celle per nodo


async def test_con_gli_strumenti_l_analista_sceglie_le_letture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen_agents.llm.base import ToolCall, ToolTurn

    asked, clients = _radar_finto(monkeypatch)
    turno = ToolTurn(
        text="",
        tool_calls=(ToolCall("t1", "radar_rain", {"lon": 15.1, "lat": 38.5, "hours": 6}),),
        stop_reason="tool_use",
    )
    fabbrica = _FabbricaStrumenti([turno])
    node = RiskAnalystNode(
        fabbrica,
        evidenze=EvidenzeSettings(
            enabled=True,
            piano={"landslide": [("radar_rain", 2, {})]},
            strumenti=True,
            strumenti_per_pericolo={"landslide": ["radar_rain", "landslides_near"]},
        ),
        clients=clients,
    )
    out = await node.run(_ctx())
    # Solo la lettura scelta dal modello: il piano non è girato.
    assert asked == [(15.1, 38.5, 6)]
    primo, ultimo = fabbrica.client.tool_calls
    assert ultimo[2] == "auto"  # il modello ha risposto senza chiedere altro
    assert primo[1] == ("radar_rain", "landslides_near") and primo[2] == "auto"
    assert "lon=15.10000 lat=38.50000" in primo[0][-1].content  # i centroidi nel messaggio
    assert fabbrica.client.calls == []  # nessuna chiamata senza strumenti
    assert out.notes["analista"] == {
        "percorso": "tools",
        "ripiego": None,
        "chiamate_strumenti": 1,
        "errori_strumenti": 0,
    }
    assert out.notes["evidenze"] == [
        {
            "fonte": "dpc_radar",
            "lettura": "radar_rain",
            "argomenti": {"lon": 15.1, "lat": 38.5, "hours": 6},
        }
    ]
    assert out.assessment is not None and out.assessment.analysis is not None
    assert out.assessment.analysis.driver == "meteo_trigger"


async def test_senza_strumenti_nel_fornitore_si_torna_al_piano(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # llama.cpp, Ollama e lo stub non sanno chiamare strumenti: il piano della
    # fase 1 gira come prima e la traccia dice perché.
    asked, clients = _radar_finto(monkeypatch)
    factory = StubLlmClientFactory()
    out = await RiskAnalystNode(
        factory,
        evidenze=EvidenzeSettings(
            enabled=True, piano={"landslide": [("radar_rain", 2, {})]}, strumenti=True
        ),
        clients=clients,
    ).run(_ctx())
    assert asked == [(15.1, 38.5, 24), (15.3, 38.5, 24)]
    assert out.notes["analista"] == {
        "percorso": "evidence",
        "ripiego": "the client cannot call tools",
        "chiamate_strumenti": 0,
        "errori_strumenti": 0,
    }
    assert len(out.notes["evidenze"]) == 2


async def test_un_guasto_degli_strumenti_non_ferma_il_nodo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen_core.evidence import Clients

    def rotto() -> Clients:
        raise RuntimeError("client di libreria non configurato")

    fabbrica = _FabbricaStrumenti([])
    out = await RiskAnalystNode(
        fabbrica, evidenze=EvidenzeSettings(strumenti=True), clients=rotto
    ).run(_ctx())
    assert out.assessment is not None and out.assessment.analysis is not None
    assert out.notes["analista"]["percorso"] == "evidence"
    assert len(fabbrica.client.calls) == 1  # il percorso di sempre


def test_i_client_dei_fornitori_sanno_chiamare_strumenti() -> None:
    # Le sottoclassi di Limen ereditano `chat_with_tools` (Claude di Foundry
    # ce l'ha suo); llama.cpp e lo stub no, e l'analista torna al piano.
    from limen_agents.llm.base import ToolChatClient
    from pydantic import SecretStr

    from limen.agents.llm_factory.anthropic_factory import AnthropicChatClient
    from limen.agents.llm_factory.foundry_factory import (
        FoundryAnthropicChatClient,
        FoundryAzureOpenAIChatClient,
    )
    from limen.agents.llm_factory.llamacpp_factory import LlamaCppChatClient
    from limen.agents.llm_factory.openai_factory import OpenAIChatClient

    chiave = SecretStr("sk-test-non-usata")
    assert isinstance(AnthropicChatClient(chiave, "claude-haiku-4-5"), ToolChatClient)
    assert isinstance(OpenAIChatClient(chiave, "gpt-4o-mini"), ToolChatClient)
    assert isinstance(
        FoundryAzureOpenAIChatClient("https://x.example", chiave, "gpt-4o-mini"), ToolChatClient
    )
    assert isinstance(
        FoundryAnthropicChatClient("https://x.example", chiave, "claude-haiku-4-5"),
        ToolChatClient,
    )
    assert not isinstance(LlamaCppChatClient("http://127.0.0.1:1", "qwen"), ToolChatClient)
    assert not isinstance(StubLlmClientFactory().create("RiskAnalyst"), ToolChatClient)


async def test_claude_di_foundry_chiama_strumenti_col_tetto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from limen_agents.llm.base import ChatMessage, ToolSpec
    from pydantic import SecretStr

    from limen.agents.llm_factory import budget
    from limen.agents.llm_factory.foundry_factory import FoundryAnthropicChatClient

    verificati: list[str] = []
    registrati: list[dict[str, Any]] = []

    async def verifica(modello: str) -> None:
        verificati.append(modello)

    async def registra(**kw: Any) -> None:
        registrati.append(kw)

    monkeypatch.setattr(budget, "verifica", verifica)
    monkeypatch.setattr(budget, "registra", registra)
    client = FoundryAnthropicChatClient(
        "https://x.example", SecretStr("k"), "claude-haiku-4-5", ruolo="RiskAnalyst"
    )
    richieste: list[dict[str, Any]] = []

    async def create(**kw: Any) -> Any:
        richieste.append(kw)
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text="leggo"),
                SimpleNamespace(type="tool_use", id="u1", name="radar_rain", input={"lon": 1}),
            ],
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        )

    client._client = SimpleNamespace(messages=SimpleNamespace(create=create))
    turno = await client.chat_with_tools(
        [ChatMessage("system", "s"), ChatMessage("user", "u")],
        [ToolSpec("radar_rain", "rain", {"type": "object", "properties": {}})],
    )
    assert turno.tool_calls[0].name == "radar_rain" and turno.text == "leggo"
    assert richieste[0]["tools"][0]["name"] == "radar_rain"
    assert richieste[0]["tool_choice"] == {"type": "auto"} and richieste[0]["system"] == "s"
    assert verificati == ["claude-haiku-4-5"]
    assert registrati[0]["origine"] == "RiskAnalyst" and registrati[0]["output_tokens"] == 5
