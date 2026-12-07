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
