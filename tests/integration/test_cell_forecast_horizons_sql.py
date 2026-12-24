"""``/api/cell/{id}/forecast-horizons`` contro PostgreSQL vero.

Gli unit test sostituiscono la lettura: un tipo di parametro che asyncpg non
sa dedurre lì non si vede, e in produzione è un 500.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.api.jobs.ids import JOB_FORECAST_HISTORY
from limen.data.db import acquire
from limen.data.repos.cell_forecast_repo import cell_horizons

pytestmark = pytest.mark.integration


async def test_la_corsa_recente_si_legge_dal_database(reset_db: None) -> None:
    adesso = datetime.now(UTC)
    async with acquire() as conn:
        for quando in (adesso - timedelta(hours=1), adesso - timedelta(days=5)):
            await conn.execute(
                """
                INSERT INTO job_runs (job_id, scope, status, started_at, finished_at, metrics,
                                      host)
                VALUES ($1, 'flood', 'ok', $2, $2, '{"total": 3}'::jsonb, 'test')
                """,
                JOB_FORECAST_HISTORY,
                quando,
            )
    esito = await cell_horizons(cell_id="it-molise|1|1", hazard="flood", now=adesso)
    assert esito["run"] is not None
    assert esito["run"]["last_ok_at"] is not None
    assert len(esito["steps"]) == 3
