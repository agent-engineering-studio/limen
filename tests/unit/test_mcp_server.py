"""Il server ``limen-ops`` attraverso il protocollo, in processo (SDK MCP ufficiale).

Quello che un client vede deve restare quello che vedeva con FastMCP: gli
stessi nomi ``tool_*`` (35 con ciclo, testi e casi), le istruzioni di
``limen-ops``, i parametri; in più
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
    "tool_situation",
    "tool_cycle_status",
    "tool_checks_status",
    "tool_satellite_images_status",
    "tool_satellite_status",
    "tool_text_context",
    "tool_case_list",
    "tool_case_check",
    "tool_run_monitor",
    "tool_build_report",
    "tool_forecast_history",
    "tool_cycle_start",
    "tool_satellite_images_start",
    "tool_satellite_start",
    "tool_text_save",
    "tool_export",
    "tool_event_record",
    "tool_bulletin_archive",
]
_ADMIN = {
    "tool_run_monitor",
    "tool_build_report",
    "tool_forecast_history",
    "tool_cycle_start",
    "tool_satellite_images_start",
    "tool_satellite_start",
    "tool_text_save",
    "tool_export",
    "tool_event_record",
    "tool_bulletin_archive",
}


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
        situazione = next(t for t in strumenti if t.name == "tool_situation")
        assert set(situazione.input_schema["properties"]) == {"istat_code", "cell_id", "aoi_id"}
        assert not situazione.input_schema.get("required")


async def test_il_numero_dei_tool_in_claude_md() -> None:
    """La riga di CLAUDE.md su ``limen-ops`` conta i ``tool_*``: deve dire il vero."""
    import re
    from pathlib import Path

    testo = (Path(__file__).parents[2] / "CLAUDE.md").read_text(encoding="utf-8")
    riga = next(r for r in testo.splitlines() if "`limen-ops` also serves the open data" in r)
    dichiarati = {int(n) for n in re.findall(r"the (\d+) `tool_\*`", riga)}
    async with Client(server._build_server(dati_aperti=False)) as client:
        nomi = [t.name for t in (await client.list_tools()).tools]
    assert dichiarati == {sum(n.startswith("tool_") for n in nomi)}


async def test_tool_situation_vuole_un_solo_oggetto(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.core import situation as sit

    chiesti: list[tuple[str, str]] = []

    async def _carica(kind: str, object_id: str, **_: Any) -> None:
        chiesti.append((kind, object_id))
        return None

    monkeypatch.setattr(sit, "load_object_situation", _carica)
    assert "error" in await server.tool_situation()
    assert "error" in await server.tool_situation(istat_code="063049", aoi_id="it-x")
    r = await server.tool_situation(cell_id="it-x|1|2")
    assert r == {"error": "cell 'it-x|1|2' not found"}
    await server.tool_situation(aoi_id="it-x")
    await server.tool_situation(istat_code="063049")
    assert chiesti == [("cell", "it-x|1|2"), ("aoi", "it-x"), ("comune", "063049")]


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
        # Nessun nome in comune: i 14 di limen-agents, poi i 38 di Limen, tutti.
        assert nomi == [*_DATI_APERTI, *_NOMI]
        assert len(set(nomi)) == len(nomi) == 52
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

    for valore, attesi in (("false", 38), ("true", 52)):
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


#: I quattro strumenti del protocollo delle applicazioni di OpenDecision (#768).
_OPENDECISION = ["describe_application", "gather_evidence", "on_decision", "report_outcome"]


async def test_strumenti_opendecision_solo_se_accesi(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.config import settings as impostazioni

    for valore, attesi in (("false", []), ("true", _OPENDECISION)):
        monkeypatch.setenv("OPENDECISION__MCP_TOOLS", valore)
        impostazioni.get_settings.cache_clear()
        try:
            async with Client(server._build_server(dati_aperti=False)) as client:
                strumenti = (await client.list_tools()).tools
                nomi = [t.name for t in strumenti]
                assert [n for n in nomi if n in _OPENDECISION] == attesi
                assert nomi[: -len(_ADMIN) - len(attesi)] == _NOMI[: -len(_ADMIN)]
                for t in strumenti:
                    if t.name in _OPENDECISION:
                        assert t.annotations is not None and t.annotations.read_only_hint
        finally:
            impostazioni.get_settings.cache_clear()


async def test_il_protocollo_attraverso_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    """Come OpenDecision chiama: argomenti del protocollo, risultato oggetto JSON."""
    from limen.config import settings as impostazioni
    from limen.core import opendecision

    monkeypatch.setenv("OPENDECISION__MCP_TOOLS", "true")
    monkeypatch.setenv("PUBBLICO__URL", "https://limen.example.it")
    impostazioni.get_settings.cache_clear()

    async def _niente(kind: str, object_id: str, **_: Any) -> None:
        return None

    original = opendecision.gather_evidence

    async def _raccogli(protocol_version: str, obj: Any, domain: str = "") -> dict[str, Any]:
        return await original(protocol_version, obj, domain, loader=_niente)

    monkeypatch.setattr(opendecision, "gather_evidence", _raccogli)
    notifica = opendecision.on_decision

    async def _carica(kind: str, object_id: str, **_: Any) -> Any:
        from tests.unit.test_situation import build

        return build()

    async def _decidi(protocol_version: str, decision: Any) -> dict[str, Any]:
        return await notifica(protocol_version, decision, loader=_carica)

    monkeypatch.setattr(opendecision, "on_decision", _decidi)
    oggetto = {"kind": "comune", "id": "063049", "label": "Napoli", "url": ""}
    decisione = {
        "id": "d1",
        "url": "https://od.example.it/decisioni/d1",
        "question": "?",
        "object": oggetto,
        "option_id": None,
        "option_label": None,
        "decision": "Decisione",
        "rationale": "",
        "signer_name": "Maria Rossi",
        "signed_at": "2026-11-28T10:20:00+00:00",
        "review_at": None,
    }
    try:
        async with Client(server._build_server(dati_aperti=False)) as client:
            d = _dati(await client.call_tool("describe_application", {"protocol_version": "1.1"}))
            assert d["profile"] == "situation_room"
            r = _dati(
                await client.call_tool(
                    "gather_evidence",
                    {
                        "protocol_version": "1.1",
                        "object": oggetto,
                        "question": "Chiudiamo la strada?",
                        "domain": "frane",
                        "options": [{"id": "A", "label": "Chiudere"}],
                    },
                )
            )
            assert r["evidence"] == [] and "063049" in r["unknowns"][0]
            a = _dati(
                await client.call_tool(
                    "on_decision", {"protocol_version": "1.0", "decision": decisione}
                )
            )
            assert a["actions"][0]["url"] == "https://limen.example.it/#/workspace/dossier/063049"
            assert a["actions"][1]["url"] == (
                "https://limen.example.it/api/situation/cap/comune/063049"
            )
    finally:
        impostazioni.get_settings.cache_clear()
