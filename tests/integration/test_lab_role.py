"""Il ruolo del laboratorio legge tutto e scrive solo la sua coda (#873, migrazione 110)."""

from __future__ import annotations

import pytest

from limen.data.db import acquire

pytestmark = pytest.mark.integration

_SCRIVE = {
    ("esperimenti", "INSERT"),
    ("esperimenti", "UPDATE"),
    ("esperimenti_tentativi", "INSERT"),
    ("esperimenti_tentativi", "UPDATE"),
    ("lab_exposures", "INSERT"),
    ("lab_parameter_audit", "INSERT"),
    # La prova prospettica in ombra (migrazione 126).
    ("lab_prospective_evidence", "INSERT"),
}

_SCRITTURE = """
SELECT c.relname, p.priv
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN unnest(ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) AS p(priv)
WHERE n.nspname IN ('public', 'sorgenti') AND c.relkind IN ('r', 'p')
  AND NOT c.relispartition
  AND has_table_privilege('limen_lab', c.oid, p.priv)
"""


async def test_il_laboratorio_scrive_solo_la_sua_coda(pg_pool: object) -> None:
    async with acquire() as conn:
        scritture = {(r["relname"], r["priv"]) for r in await conn.fetch(_SCRITTURE)}
    assert scritture == _SCRIVE


async def test_il_laboratorio_non_scrive_la_verita(pg_pool: object) -> None:
    """Un esperimento non riscrive il proprio metro: la verità è di `limen_lab_agents` (125)."""
    async with acquire() as conn:
        for tabella in (
            "verifiche_eventi",
            "landslide_events",
            "candidati_eventi",
            "spesa_llm",
            "spiegazioni_regione",
            "lab_planner_sessions",
            "job_runs",
        ):
            for priv in ("INSERT", "UPDATE"):
                can = await conn.fetchval(
                    "SELECT has_table_privilege('limen_lab', $1, $2)", f"public.{tabella}", priv
                )
                assert not can, (tabella, priv)


async def test_il_laboratorio_legge_le_misure_ma_non_i_dati_dei_cittadini(
    pg_pool: object,
) -> None:
    async with acquire() as conn:

        async def legge(tabella: str) -> bool:
            return bool(
                await conn.fetchval(
                    "SELECT has_table_privilege('limen_lab', $1, 'SELECT')", tabella
                )
            )

        for t in ("risk_assessments", "cell_static_factors", "lab_holdouts", "schema_migrations"):
            assert await legge(f"public.{t}"), t
        for t in ("sensori_registranti", "sensori_richieste", "sensori_ttn"):
            assert not await legge(f"public.{t}"), t


_COLONNE_SENSIBILI = """
SELECT c.table_schema || '.' || c.table_name || '.' || c.column_name AS colonna
FROM information_schema.columns c
WHERE c.table_schema IN ('public', 'sorgenti')
  AND c.column_name ~* $1
  AND has_table_privilege(
      $2::name, quote_ident(c.table_schema) || '.' || quote_ident(c.table_name), 'SELECT'
  )
"""
#: Nomi di colonna che hanno l'aria di un dato personale o di una chiave.
_SENSIBILE = "(email|chat_id|password|secret|segreto|api_key|app_key|access_token|telefono)"


@pytest.mark.parametrize("ruolo", ["limen_lab", "limen_lab_agents"])
async def test_il_laboratorio_non_legge_colonne_personali_o_chiavi(
    pg_pool: object, ruolo: str
) -> None:
    """Una tabella nuova con un'email o una chiave non deve finire leggibile dal laboratorio."""
    async with acquire() as conn:
        colonne = [r["colonna"] for r in await conn.fetch(_COLONNE_SENSIBILI, _SENSIBILE, ruolo)]
    assert colonne == []


async def test_lo_stato_di_una_versione_passa_solo_dalle_funzioni(pg_pool: object) -> None:
    """Dalla 129 il laboratorio non ha UPDATE su una versione: solo le funzioni di `limen`."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT column_name, has_column_privilege('limen_lab',"
            " 'lab_parameter_versions', column_name, 'UPDATE') AS can"
            " FROM information_schema.columns WHERE table_name = 'lab_parameter_versions'"
        )
    aggiornabili = {r["column_name"] for r in rows if r["can"]}
    assert aggiornabili == set()
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT column_name, has_column_privilege('limen_lab',"
            " 'lab_parameter_versions', column_name, 'INSERT') AS can"
            " FROM information_schema.columns WHERE table_name = 'lab_parameter_versions'"
        )
    inseribili = {r["column_name"] for r in rows if r["can"]}
    assert inseribili == {
        "hazard_type",
        "kind",
        "params",
        "params_sha256",
        "source_experiment_id",
        "gate",
    }


async def test_il_laboratorio_non_inserisce_una_versione_gia_attiva(pg_pool: object) -> None:
    async with acquire() as conn:
        can = await conn.fetchval(
            "SELECT has_column_privilege('limen_lab', 'lab_parameter_versions', 'status', 'INSERT')"
        )
    assert can is False


async def test_di_una_proposta_il_laboratorio_cambia_solo_stato_e_decisione(
    pg_pool: object,
) -> None:
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT column_name,"
            " has_column_privilege('limen_lab', 'lab_proposte', column_name, 'UPDATE') AS upd,"
            " has_column_privilege('limen_lab', 'lab_proposte', column_name, 'INSERT') AS ins"
            " FROM information_schema.columns WHERE table_name = 'lab_proposte'"
        )
    assert {r["column_name"] for r in rows if r["upd"]} == {
        "stato",
        "motivi",
        "esperimento_id",
        "deciso_da",
        "deciso_at",
    }
    assert "stato" not in {r["column_name"] for r in rows if r["ins"]}


async def test_il_laboratorio_fa_avanzare_una_campagna(reset_db: None, pg_pool: object) -> None:
    """Il runner gira come limen_lab: blocca la riga, lega la corsa, salva lo stato (#876)."""
    async with acquire() as conn, conn.transaction():
        cid = await conn.fetchval(
            "INSERT INTO lab_campaigns (hazard_type, command, knob, strategy, config_sha256,"
            " ladder, candidates, state, created_by) VALUES ('landslide', 'backtest', 'k',"
            " 'halving', 'x', '{}', '{}', '{}', 'test') RETURNING id"
        )
        await conn.execute("SET LOCAL ROLE limen_lab")
        await conn.fetchrow("SELECT id FROM lab_campaigns WHERE id = $1 FOR UPDATE", cid)
        eid = await conn.fetchval(
            "INSERT INTO esperimenti (nome, comando, parametri) VALUES ('c', 'backtest', '{}')"
            " RETURNING id"
        )
        await conn.execute(
            "INSERT INTO lab_campaign_runs (campaign_id, candidate, fidelity, subset,"
            " experiment_id) VALUES ($1, '0.1', 'screening', 's', $2)",
            cid,
            eid,
        )
        await conn.execute(
            "UPDATE lab_campaigns SET state = '{}', status = 'done', spent_hours = 1,"
            " updated_at = now() WHERE id = $1",
            cid,
        )
        with pytest.raises(Exception, match="permission denied"):
            await conn.execute("UPDATE lab_campaigns SET ladder = '{}' WHERE id = $1", cid)
