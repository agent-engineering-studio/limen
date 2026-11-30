"""Il server ``limen-ops`` attraverso il protocollo, in processo (SDK MCP ufficiale).

Quello che un client vede deve restare quello che vedeva con FastMCP: gli
stessi 23 nomi ``tool_*``, le istruzioni di ``limen-ops``, i parametri; in più
gli strumenti admin dicono che scrivono.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

pytest.importorskip("mcp.server.mcpserver")

from mcp.client import Client

from limen.mcp import server

_NOMI = [
    "tool_radar_rain_at",
    "tool_radar_area_summary",
    "tool_radar_storm_now",
    "tool_radar_rain_ahead",
    "tool_radar_official_alert",
    "tool_radar_rarity",
    "tool_radar_status",
    "tool_landslide_zone_rain",
    "tool_rain_before_landslides",
    "tool_risk_summary",
    "tool_top_risk_cells",
    "tool_cell_breakdown",
    "tool_recent_alerts",
    "tool_hazards",
    "tool_national_report",
    "tool_multi_hazard_summary",
    "tool_comune_risk",
    "tool_top_comuni",
    "tool_ems_attivazioni",
    "tool_ems_registro_comuni",
    "tool_run_monitor",
    "tool_build_report",
    "tool_forecast_history",
]
_ADMIN = {"tool_run_monitor", "tool_build_report", "tool_forecast_history"}


def _dati(risultato: Any) -> Any:
    assert not risultato.is_error, risultato.content
    if risultato.structured_content is not None:
        return risultato.structured_content
    return json.loads(risultato.content[0].text)


async def test_nomi_istruzioni_e_annotazioni() -> None:
    async with Client(server._build_server(dati_aperti=False)) as client:
        assert client.server_info is not None and client.server_info.name == "limen-ops"
        assert client.instructions == server.SERVER_INSTRUCTIONS
        strumenti = (await client.list_tools()).tools
        assert [t.name for t in strumenti] == _NOMI
        for t in strumenti:
            assert t.annotations is not None, t.name
            assert t.annotations.read_only_hint is (t.name not in _ADMIN), t.name
            assert t.description, t.name
        pioggia = next(t for t in strumenti if t.name == "tool_radar_rain_at")
        assert set(pioggia.input_schema["required"]) == {"lon", "lat"}
        assert pioggia.input_schema["properties"]["hours"]["default"] == 1
        monitor = next(t for t in strumenti if t.name == "tool_run_monitor")
        assert set(monitor.input_schema["required"]) == {"aoi_id", "admin_token"}


async def test_una_chiamata_e_il_token_admin(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _pericoli() -> dict[str, Any]:
        return {"enabled": ["landslide"]}

    monkeypatch.setattr(server, "hazards", _pericoli)
    monkeypatch.delenv("MCP_ADMIN_TOKEN", raising=False)
    async with Client(server._build_server()) as client:
        assert _dati(await client.call_tool("tool_hazards", {})) == {"enabled": ["landslide"]}
        negato = _dati(await client.call_tool("tool_build_report", {"admin_token": "x"}))
        assert "error" in negato


#: Gli strumenti di limen-agents sui dati aperti (``MCP__DATI_APERTI``).
_DATI_APERTI = [
    "rain_at",
    "storms_now",
    "landslides_near",
    "earthquakes_near",
    "fire_danger",
    "fires_in_area",
    "river_discharge",
    "flood_activations",
    "flood_activation_summary",
    "flood_water",
    "ground_motion",
    "ground_motion_before",
    "evidence",
    "check_numbers",
]


async def test_i_dati_aperti_accanto_agli_strumenti_di_limen() -> None:
    from limen_agents.mcp_server import READING_RULES, default_instructions

    async with Client(server._build_server(dati_aperti=True)) as client:
        strumenti = (await client.list_tools()).tools
        nomi = [t.name for t in strumenti]
        # Nessun nome in comune: i 14 di limen-agents, poi i 23 di Limen, tutti.
        assert nomi == [*_DATI_APERTI, *_NOMI]
        assert len(set(nomi)) == len(nomi) == 37
        for t in strumenti:
            if t.name in _DATI_APERTI:
                assert t.annotations is not None and t.annotations.read_only_hint, t.name
        # Le istruzioni: quelle di limen-ops, poi le regole delle fonti.
        assert client.instructions is not None
        assert client.instructions.startswith(server.SERVER_INSTRUCTIONS.rstrip())
        assert server.PONTE_DATI_APERTI in client.instructions
        assert client.instructions.endswith(default_instructions())
        assert READING_RULES in client.instructions


async def test_dati_aperti_dalle_impostazioni(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.config import settings as impostazioni

    for valore, attesi in (("false", 23), ("true", 37)):
        monkeypatch.setenv("MCP__DATI_APERTI", valore)
        impostazioni.get_settings.cache_clear()
        try:
            async with Client(server._build_server()) as client:
                assert len((await client.list_tools()).tools) == attesi
        finally:
            impostazioni.get_settings.cache_clear()


async def test_uno_strumento_dei_dati_aperti_risponde() -> None:
    # check_numbers non legge la rete: prova che il lifespan apre i client
    # delle librerie e che lo strumento gira dentro limen-ops.
    async with Client(server._build_server(dati_aperti=True)) as client:
        risultato = await client.call_tool(
            "check_numbers", {"text": "piovono 12.4 mm, poi 48.6 mm", "source": '{"mm": 12.4}'}
        )
        assert _dati(risultato)["not_in_the_source"] == ["48.6"]


def test_la_protezione_dal_rebinding_segue_l_indirizzo() -> None:
    # Su loopback decide l'SDK (solo Host e Origin locali); su 0.0.0.0 i client
    # arrivano col nome del servizio, e la protezione resta spenta come in FastMCP.
    assert server._sicurezza_trasporto("127.0.0.1") is None
    assert server._sicurezza_trasporto("localhost") is None
    aperta = server._sicurezza_trasporto("0.0.0.0")
    assert aperta is not None and aperta.enable_dns_rebinding_protection is False


_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "0"},
    },
}
_INTESTAZIONI = {"Accept": "application/json, text/event-stream"}


@pytest.mark.parametrize(
    ("bind", "host", "origine", "atteso"),
    [
        # Nel container (0.0.0.0): il nome del servizio passa, con o senza Origin.
        ("0.0.0.0", "limen-mcp:8766", None, 200),
        ("0.0.0.0", "limen-mcp:8766", "http://altro.example", 200),
        # Dalla porta pubblicata su loopback: un altro sito nel browser no (come FastMCP).
        ("0.0.0.0", "localhost:8766", None, 200),
        ("0.0.0.0", "localhost:8766", "http://localhost:3000", 200),
        ("0.0.0.0", "localhost:8766", "http://altro.example", 403),
        # Su loopback decide l'SDK: solo Host e Origin locali.
        ("127.0.0.1", "localhost:8766", None, 200),
        ("127.0.0.1", "limen-mcp:8766", None, 421),
        ("127.0.0.1", "localhost:8766", "http://altro.example", 403),
    ],
)
def test_host_e_origin_sul_trasporto_http(
    bind: str, host: str, origine: str | None, atteso: int
) -> None:
    from starlette.testclient import TestClient

    intestazioni = dict(_INTESTAZIONI, Host=host)
    if origine:
        intestazioni["Origin"] = origine
    with TestClient(server._app_http(server._build_server(), bind)) as http:
        risposta = http.post("/mcp", json=_INIT, headers=intestazioni)
    assert risposta.status_code == atteso
