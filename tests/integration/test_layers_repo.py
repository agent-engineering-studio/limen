"""Catalogo dei livelli (#844): la freschezza per pericolo e la copertura reale."""

from __future__ import annotations

import pytest

from limen.cli.seed import run as run_seed
from limen.core import layer_catalogue
from limen.data.db import acquire
from limen.data.repos import layers_repo
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration


async def test_freshness_counts_unmeasured_and_reads_the_forecast_run(pg_pool: object) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    async with acquire() as conn:
        await conn.execute("TRUNCATE latest_risk, latest_forecast")
        celle = [
            r["id"]
            for r in await conn.fetch(
                "SELECT id FROM grid_cells WHERE aoi_id = $1 ORDER BY id LIMIT 3", SEED_SMALL_AOI
            )
        ]
        for i, cella in enumerate(celle):
            await conn.execute(
                """
                INSERT INTO latest_risk (cell_id, hazard_type, score, class, horizon,
                                         pipeline_version, computed_at, factors, measured)
                VALUES ($1, 'flood', 0, 'None', '24h', 'v1', now(), '{}'::jsonb, $2)
                """,
                cella,
                None if i == 0 else i != 1,
            )
        await conn.execute(
            """
            INSERT INTO latest_forecast
                (cell_id, hazard_type, horizon_h, score, class, run_at, target_at, measured)
            VALUES ($1, 'wildfire', 24, 0.5, 'Moderate', now(), now() + interval '24 hours', true)
            """,
            celle[0],
        )

    f = await layers_repo.freshness()

    assert f["flood"].assessed_cells == 3
    # NULL è storico e si legge come misurato: solo il `false` conta.
    assert f["flood"].unmeasured_cells == 1
    assert f["flood"].last_assessed_at is not None
    assert f["flood"].last_forecast_at is None
    assert f["wildfire"].assessed_cells == 0
    assert f["wildfire"].last_forecast_at is not None


async def test_the_catalogue_reads_the_coverage_of_the_seeded_grid(pg_pool: object) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    async with acquire() as conn:
        await conn.execute("TRUNCATE cell_static_factors CASCADE")
        # Altri test lasciano le loro AOI: ognuna con celle e senza DTM manca.
        regions_with_cells = await conn.fetchval("SELECT count(DISTINCT aoi_id) FROM grid_cells")

    report = await layer_catalogue.load()

    assert report["total_cells"] > 0
    dtm = next(s for s in report["static"] if s["id"] == "dtm")
    assert dtm["loaded"] == 0
    assert dtm["regions_missing"] == regions_with_cells >= 1
