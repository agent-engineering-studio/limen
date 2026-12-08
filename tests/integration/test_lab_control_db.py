"""La pausa e il registro delle azioni contro un PostgreSQL vero (#884, migrazione 127)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from limen.cli import lab_azioni
from limen.core import lab_control
from limen.data.db import acquire

pytestmark = pytest.mark.integration


async def test_the_control_row_exists_and_starts_unpaused(pg_pool: object) -> None:
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM lab_control") == 1
    assert await lab_control.is_paused() is False


async def test_pause_and_resume_are_recorded_with_their_actor(pg_pool: object) -> None:
    await lab_azioni.pausa("cli:prova")
    assert await lab_control.is_paused() is True
    stato = await lab_control.state()
    assert stato["paused"] is True and stato["changed_by"] == "cli:prova"
    await lab_azioni.riprendi("mcp")
    assert await lab_control.is_paused() is False
    async with acquire() as conn:
        righe = await conn.fetch(
            "SELECT actor, action FROM lab_actions WHERE action IN ('lab_pause', 'lab_resume')"
            " ORDER BY id DESC LIMIT 2"
        )
    assert [(r["actor"], r["action"]) for r in righe] == [
        ("mcp", "lab_resume"),
        ("cli:prova", "lab_pause"),
    ]


def _dict(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else json.loads(v)


async def test_pause_records_the_note_and_the_state_before(pg_pool: object) -> None:
    await lab_azioni.riprendi("cli:prima")
    await lab_azioni.pausa("cli:prova", "manutenzione del disco")
    await lab_azioni.riprendi("mcp", "disco a posto")
    async with acquire() as conn:
        righe = await conn.fetch(
            "SELECT action, detail FROM lab_actions WHERE action IN ('lab_pause', 'lab_resume')"
            " ORDER BY id DESC LIMIT 2"
        )
    ripresa, pausa = (_dict(r["detail"]) for r in righe)
    assert pausa["nota"] == "manutenzione del disco"
    assert pausa["previous"]["paused"] is False
    assert pausa["previous"]["changed_by"] == "cli:prima"
    assert ripresa["nota"] == "disco a posto"
    assert ripresa["previous"]["paused"] is True
    assert ripresa["previous"]["changed_by"] == "cli:prova"


async def test_the_control_table_keeps_one_row(pg_pool: object) -> None:
    async with acquire() as conn:
        with pytest.raises(Exception, match="lab_control"):
            await conn.execute("INSERT INTO lab_control (id) VALUES (2)")


async def test_roles_can_do_what_the_tools_need(pg_pool: object) -> None:
    """`limen_lab` (lab, lab-api) scrive pausa e registro, e anche coda e parametri;
    `limen_lab_agents` legge la pausa e, per il decisore (131), scrive il registro."""
    async with acquire() as conn:

        async def tabella(ruolo: str, nome: str, priv: str) -> bool:
            return bool(
                await conn.fetchval(
                    "SELECT has_table_privilege($1, $2, $3)", ruolo, f"public.{nome}", priv
                )
            )

        async def colonna(ruolo: str, nome: str, col: str, priv: str) -> bool:
            return bool(
                await conn.fetchval(
                    "SELECT has_column_privilege($1, $2, $3, $4)",
                    ruolo,
                    f"public.{nome}",
                    col,
                    priv,
                )
            )

        assert await tabella("limen_lab", "lab_control", "SELECT")
        assert await colonna("limen_lab", "lab_control", "paused", "UPDATE")
        assert await colonna("limen_lab", "lab_actions", "detail", "INSERT")
        assert await tabella("limen_lab", "esperimenti", "UPDATE")
        assert await tabella("limen_lab", "lab_parameter_audit", "INSERT")
        assert not await colonna("limen_lab", "lab_parameter_versions", "status", "UPDATE")
        assert await tabella("limen_lab_agents", "lab_control", "SELECT")
        assert not await colonna("limen_lab_agents", "lab_control", "paused", "UPDATE")
        # Il decisore AI (131) registra le sue azioni nel registro.
        assert await colonna("limen_lab_agents", "lab_actions", "detail", "INSERT")
