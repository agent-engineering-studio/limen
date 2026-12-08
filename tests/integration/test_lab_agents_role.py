"""`limen_lab_agents` scrive i job AI e la verità, e nient'altro (migrazione 125)."""

from __future__ import annotations

import pytest

from limen.data.db import acquire

pytestmark = pytest.mark.integration

#: Scritture a livello di tabella; quelle per colonna sono nei test sotto.
_SCRIVE_TABELLA = {
    ("spiegazioni_regione", "INSERT"),
    ("spiegazioni_regione", "UPDATE"),
    ("verifiche_eventi", "INSERT"),
    ("verifiche_eventi", "UPDATE"),
    ("landslide_events", "INSERT"),
    ("landslide_events", "UPDATE"),
    ("candidati_eventi", "INSERT"),
    ("candidati_eventi", "UPDATE"),
    ("lab_planner_sessions", "INSERT"),
}
_SOLO_COLONNE = {
    "job_runs",
    "spesa_llm",
    "lab_proposte",
    "esperimenti",
    # Il decisore AI (131): le decisioni, il registro delle azioni, l'audit dei parametri.
    "lab_ai_decisions",
    "lab_actions",
    "lab_parameter_audit",
}

_SCRITTURE = """
SELECT c.relname, p.priv
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN unnest(ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) AS p(priv)
WHERE n.nspname IN ('public', 'sorgenti') AND c.relkind IN ('r', 'p')
  AND NOT c.relispartition
  AND has_table_privilege('limen_lab_agents', c.oid, p.priv)
"""


async def test_agents_write_whole_tables_only_where_listed(pg_pool: object) -> None:
    async with acquire() as conn:
        scritture = {(r["relname"], r["priv"]) for r in await conn.fetch(_SCRITTURE)}
    assert scritture == _SCRIVE_TABELLA


async def _colonne(tabella: str, priv: str) -> set[str]:
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT column_name,"
            " has_column_privilege('limen_lab_agents', $1, column_name, $2) AS can"
            " FROM information_schema.columns WHERE table_name = $3",
            f"public.{tabella}",
            priv,
            tabella,
        )
    return {r["column_name"] for r in rows if r["can"]}


async def test_agents_write_only_the_columns_the_repos_write(pg_pool: object) -> None:
    assert await _colonne("job_runs", "INSERT") == {"job_id", "scope", "host"}
    assert await _colonne("job_runs", "UPDATE") == {"finished_at", "status", "metrics", "error"}
    assert await _colonne("spesa_llm", "INSERT") == {
        "origine",
        "riferimento",
        "modello",
        "input_tokens",
        "output_tokens",
        "costo_usd",
    }
    assert await _colonne("spesa_llm", "UPDATE") == set()
    assert await _colonne("app_cache", "INSERT") == {"key", "value", "expires_at"}
    assert await _colonne("app_cache", "UPDATE") == {"value", "expires_at"}
    assert await _colonne("lab_proposte", "UPDATE") == {
        "stato",
        "motivi",
        "esperimento_id",
        "deciso_da",
        "deciso_at",
    }
    assert "stato" not in await _colonne("lab_proposte", "INSERT")
    assert "stato" not in await _colonne("esperimenti", "INSERT")
    # GO/NO-GO del decisore AI (131), con la revisione che `lab decide` riscrive.
    assert await _colonne("esperimenti", "UPDATE") == {
        "decisione",
        "decisione_nota",
        "decisione_at",
        "review",
    }
    assert await _colonne("lab_actions", "INSERT") == {"actor", "action", "target", "detail"}
    assert await _colonne("lab_ai_decisions", "UPDATE") == {
        "executed",
        "outcome",
        "outcome_at",
        "outcome_note",
        "outcome_self_assessed",
    }
    assert "outcome" not in await _colonne("lab_ai_decisions", "INSERT")


async def test_agents_cannot_write_scoring_alerts_or_the_lab_queue(pg_pool: object) -> None:
    async with acquire() as conn:
        for tabella in (
            "risk_assessments",
            "latest_risk",
            "comune_alerts",
            "alert_dispatches",
            "forecast_dispatches",
            "lab_parameter_versions",
            "lab_holdouts",
            "esperimenti_tentativi",
            "lab_prospective_evidence",
        ):
            for priv in ("INSERT", "UPDATE", "DELETE"):
                can = await conn.fetchval(
                    "SELECT has_table_privilege('limen_lab_agents', $1, $2)",
                    f"public.{tabella}",
                    priv,
                )
                assert not can, (tabella, priv)


async def test_agents_read_measures_but_not_citizens_data(pg_pool: object) -> None:
    async with acquire() as conn:

        async def legge(tabella: str) -> bool:
            return bool(
                await conn.fetchval(
                    "SELECT has_table_privilege('limen_lab_agents', $1, 'SELECT')", tabella
                )
            )

        for t in ("risk_assessments", "comune_alerts", "job_runs", "spesa_llm"):
            assert await legge(f"public.{t}"), t
        for t in (
            "sensori_registranti",
            "sensori_richieste",
            "sensori_ttn",
            "telegram_chats",
            "telegram_subscriptions",
            "telegram_outbox",
            "telegram_deliveries",
        ):
            assert not await legge(f"public.{t}"), t


async def test_agents_write_spend_and_runs_as_themselves(reset_db: None, pg_pool: object) -> None:
    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab_agents")
        rid = await conn.fetchval(
            "INSERT INTO job_runs (job_id, scope, host) VALUES ('t', NULL, 'h') RETURNING id"
        )
        await conn.execute(
            "UPDATE job_runs SET status = 'ok', finished_at = now() WHERE id = $1", rid
        )
        await conn.execute(
            "INSERT INTO spesa_llm (origine, riferimento, modello, input_tokens, output_tokens,"
            " costo_usd) VALUES ('t', NULL, 'm', 1, 1, 0.01)"
        )
        with pytest.raises(Exception, match="permission denied"):
            await conn.execute("UPDATE job_runs SET job_id = 'x' WHERE id = $1", rid)
