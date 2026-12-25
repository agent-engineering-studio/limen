"""APScheduler job-runner smoke tests.

Phase-5 already verifies ``register_jobs`` registers the right ids; here
we invoke the job callables directly to exercise the per-job code path
end-to-end (DB read + workflow run / sync run / cache cleanup).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from limen.api.dependencies import AppDependencies
from limen.api.jobs.cache_cleanup import run_cache_cleanup_job
from limen.api.jobs.hourly_monitoring import run_hourly_monitoring
from limen.cli.seed import run as run_seed
from limen.config.settings import Settings
from limen.data.db import acquire, get_pool
from limen.data.repos import ciclo_repo
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo.client import ARCHIVE_URL, FORECAST_URL
from tests.conftest import SEED_SMALL_AOI, register_flood_mocks

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
async def _reset_http() -> None:
    await SharedHttpClient.aclose()
    yield
    await SharedHttpClient.aclose()


def _hourly_payload(hours: int = 24) -> dict[str, object]:
    base = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)
    times = [(base + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(hours)]
    return {
        "latitude": 41.0,
        "longitude": 16.88,
        "hourly": {
            "time": times,
            "precipitation": [0.0] * hours,
            "soil_moisture_0_to_7cm": [0.25] * hours,
            "soil_moisture_7_to_28cm": [0.30] * hours,
            "snowfall": [0.0] * hours,
            "snow_depth": [0.0] * hours,
        },
    }


def _archive_payload() -> dict[str, object]:
    return {"daily": {"time": ["2026-05-31"], "precipitation_sum": [10.0]}}


async def _build_deps() -> AppDependencies:
    return await AppDependencies.build(
        pool=get_pool(),
        settings=Settings(),
    )


async def test_hourly_monitoring_runs_against_seeded_aois(
    reset_db: None,
    pg_pool: object,
) -> None:
    """Job iterates every seeded AOI and persists a RiskAssessment per cell."""
    # Una regione, non venti (#90): questo test ne riduce comunque la griglia
    # a sei celle, e seminare l'Italia per arrivarci costava venti minuti — da
    # solo piu' dell'intero budget del job di CI.
    await run_seed(only=[SEED_SMALL_AOI])
    async with acquire() as conn:
        # Altri test ne spengono qualcuno, e la tabella non si azzera.
        await conn.execute("UPDATE hazards SET enabled = true")
        # Trim the grids FIRST: this test needs six cells. Deleting with a
        # `NOT IN` anti-join used to blow past the pool's 30 s command
        # timeout, and pre-seeding cell_static_factors before the trim meant
        # inserting rows only to cascade-delete them a moment later. Ordered
        # this way both statements touch a handful of rows.
        await conn.execute(
            """
            DELETE FROM grid_cells g
            USING (SELECT id FROM grid_cells ORDER BY id OFFSET 6) stale
            WHERE g.id = stale.id
            """,
            timeout=300,
        )
        # Empty cell_static_factors rows so static factors load cleanly.
        await conn.execute(
            """
            INSERT INTO cell_static_factors (cell_id)
            SELECT id FROM grid_cells
            ON CONFLICT (cell_id) DO NOTHING
            """
        )
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom)"
            " SELECT '999001', 'Prova', $1, ST_Multi(ST_Union(geom)) FROM grid_cells",
            SEED_SMALL_AOI,
        )
        await conn.execute(
            "INSERT INTO cell_comune (cell_id, istat_code) SELECT id, '999001' FROM grid_cells"
        )

    deps = await _build_deps()
    with respx.mock(assert_all_called=False) as mock:
        mock.get(FORECAST_URL).mock(return_value=httpx.Response(200, json=_hourly_payload()))
        mock.get(ARCHIVE_URL).mock(return_value=httpx.Response(200, json=_archive_payload()))
        register_flood_mocks(mock)
        result = await run_hourly_monitoring(deps)

    # At least one AOI got at least one cell scored.
    assert sum(result.values()) > 0
    # Il riepilogo per comune è allo stesso giro delle celle per ogni pericolo,
    # non solo per il primo che lo ha rinfrescato.
    assert await ciclo_repo.comuni_indietro() == []


async def test_cache_cleanup_runs(reset_db: None, pg_pool: object) -> None:
    deps = await _build_deps()
    removed = await run_cache_cleanup_job(deps)
    assert removed >= 0
