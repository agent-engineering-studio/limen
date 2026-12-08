"""L'attivazione passa dalle funzioni di `limen`, non da un UPDATE del laboratorio (migr. 129)."""

from __future__ import annotations

import asyncpg
import pytest

from limen.data.db import acquire

pytestmark = pytest.mark.integration

_RULE = '{"aggregation": "day", "window_days": 2, "decay": 0.5, "cutoff": 0.4}'


async def _proposta(conn: asyncpg.Connection, sha: str, gate: str | None) -> int:
    vid: int = await conn.fetchval(
        "INSERT INTO lab_parameter_versions (hazard_type, kind, params, params_sha256, gate)"
        " VALUES ('landslide', 'alert_rule', $1::jsonb, $2, $3::jsonb) RETURNING id",
        _RULE,
        sha,
        gate,
    )
    await conn.execute(
        "INSERT INTO lab_prospective_evidence (version_id, reference_version_id, hazard_type,"
        " measured_from, measured_to, events, episodes)"
        " VALUES ($1, NULL, 'landslide', now() - interval '7 days', now(), 30, 10)",
        vid,
    )
    return vid


async def test_il_laboratorio_non_cambia_lo_stato_con_un_update(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn, conn.transaction():
        vid = await _proposta(conn, "a", '{"outcome": "GO"}')
        await conn.execute("SET LOCAL ROLE limen_lab")
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute(
                "UPDATE lab_parameter_versions SET status = 'active' WHERE id = $1", vid
            )


async def test_la_funzione_attiva_solo_una_proposta_con_il_gate_go(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn:
        senza_go = await _proposta(conn, "a", '{"outcome": "INDETERMINATE"}')
        con_go = await _proposta(conn, "b", '{"outcome": "GO"}')

    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        with pytest.raises(asyncpg.PostgresError, match="gate GO") as rifiuto:
            await conn.execute("SELECT lab_params_activate($1, NULL, 'test', NULL)", senza_go)
    assert rifiuto.value.sqlstate == "LP002"

    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        await conn.execute("SELECT lab_params_activate($1, NULL, 'test', NULL)", con_go)

    async with acquire() as conn:
        stati = {
            r["id"]: r["status"]
            for r in await conn.fetch("SELECT id, status FROM lab_parameter_versions")
        }
        audit = await conn.fetch("SELECT version_id, action, actor FROM lab_parameter_audit")
    assert stati == {senza_go: "proposed", con_go: "active"}
    assert [(r["version_id"], r["action"], r["actor"]) for r in audit] == [
        (con_go, "activate", "test")
    ]


async def test_il_rollback_della_funzione_riapre_la_finestra(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn:
        prima = await _proposta(conn, "a", '{"outcome": "GO"}')
        await conn.execute("SELECT lab_params_activate($1, NULL, 't', NULL)", prima)
        dopo: int = await conn.fetchval(
            "INSERT INTO lab_parameter_versions (hazard_type, kind, params, params_sha256, gate)"
            " VALUES ('landslide', 'alert_rule', $1::jsonb, 'b', '{\"outcome\": \"GO\"}')"
            " RETURNING id",
            _RULE,
        )
        await conn.execute(
            "INSERT INTO lab_prospective_evidence (version_id, reference_version_id,"
            " hazard_type, measured_from, measured_to, events, episodes)"
            " VALUES ($1, $2, 'landslide', now() - interval '7 days', now(), 30, 10)",
            dopo,
            prima,
        )
        await conn.execute("SELECT lab_params_activate($1, $2, 't', NULL)", dopo, prima)
        attivata_prima = await conn.fetchval(
            "SELECT activated_at FROM lab_parameter_versions WHERE id = $1", prima
        )

    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        with pytest.raises(asyncpg.PostgresError) as cas:
            await conn.execute(
                "SELECT lab_params_rollback('landslide', 'alert_rule', $1, 't', '[]')", prima
            )
    assert cas.value.sqlstate == "LP001"

    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        restored = await conn.fetchval(
            "SELECT lab_params_rollback('landslide', 'alert_rule', $1, 't', '[\"prova\"]')", dopo
        )
    assert restored == prima
    async with acquire() as conn:
        riattivata = await conn.fetchval(
            "SELECT activated_at FROM lab_parameter_versions WHERE id = $1", prima
        )
        motivi = await conn.fetchval(
            "SELECT reasons FROM lab_parameter_audit WHERE action = 'rollback'"
        )
    assert riattivata > attivata_prima
    assert "prova" in motivi and f"torna attiva: {prima}" in motivi


async def test_solo_il_laboratorio_esegue_le_funzioni(pg_pool: object) -> None:
    async with acquire() as conn:
        for ruolo, atteso in (("limen_lab", True), ("limen_tiles", False)):
            can = await conn.fetchval(
                "SELECT has_function_privilege($1,"
                " 'lab_params_activate(bigint, bigint, text, jsonb)', 'EXECUTE')",
                ruolo,
            )
            assert can is atteso, ruolo


async def test_il_rifiuto_della_130_e_solo_del_laboratorio(pg_pool: object) -> None:
    async with acquire() as conn:
        vecchia = await conn.fetchval("SELECT to_regprocedure('lab_params_reject(bigint)')")
        for ruolo, atteso in (("limen_lab", True), ("limen_tiles", False)):
            can = await conn.fetchval(
                "SELECT has_function_privilege($1,"
                " 'lab_params_reject(bigint, text, jsonb, jsonb, boolean)', 'EXECUTE')",
                ruolo,
            )
            assert can is atteso, ruolo
    assert vecchia is None
