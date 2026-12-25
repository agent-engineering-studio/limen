"""Map-materialized-view refresh helper.

Wraps the ``refresh_mv_latest_risk()`` SQL function added by migration
``007_map_views.sql``. Callers (PersistResult executor + ad-hoc CLI)
invoke :func:`refresh_latest_risk` instead of issuing the
``REFRESH MATERIALIZED VIEW`` statement directly — keeps the fallback
logic (CONCURRENTLY → non-concurrent on first invocation) in one place.
"""

from __future__ import annotations

from limen.core.logging import get_logger
from limen.data.db import acquire
from limen.data.repos import ciclo_repo

log = get_logger(__name__)


async def refresh_latest_risk() -> int:
    """Refresh ``mv_latest_risk``. Returns the SQL function's status code.

    Status semantics (mirror :func:`refresh_mv_latest_risk` in the SQL
    migration):

    * ``1`` → ``REFRESH MATERIALIZED VIEW CONCURRENTLY`` succeeded.
    * ``0`` → fell back to a blocking refresh (first run).
    * ``-1`` → refresh failed; details are in the Postgres log.
    """
    async with acquire() as conn:
        result = await conn.fetchval("SELECT refresh_mv_latest_risk()")
    code = int(result) if result is not None else -1
    log.info("map_views.refresh", code=code)
    return code


async def refresh_after_run() -> None:
    """Il rollup per comune in pari con l'ultima regione di un giro.

    Durante lo sweep il refresh si salta per cinque minuti dopo il primo, e lo
    sweep ne dura due: senza questo le altre regioni resterebbero all'ora
    prima, anche col rischio in salita. Best effort come nel persist.
    """
    try:
        async with acquire() as conn, conn.transaction():
            await conn.execute(
                "UPDATE mv_refresh_state SET refreshed_at = to_timestamp(0)"
                " WHERE view_name = 'mv_latest_risk'"
            )
            code = await conn.fetchval("SELECT refresh_mv_latest_risk()")
        # La funzione SQL torna 1 anche se il REFRESH dentro è fallito: si
        # guarda il risultato.
        indietro = await ciclo_repo.comuni_indietro()
        if code != 1 or indietro:
            log.error("map_views.refresh_after_run_failed", code=code, indietro=len(indietro))
    except Exception as exc:
        log.error(
            "map_views.refresh_after_run_failed", error=str(exc), error_type=type(exc).__name__
        )
