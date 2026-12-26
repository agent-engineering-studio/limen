"""Le frane datate di ``limen soil-landslides`` (#1061), contro un Postgres vero."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from limen.cli import soil_landslides
from limen.cli.seed import run as run_seed
from limen.data.db import acquire
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration


@pytest.fixture()
async def aoi(reset_db: None) -> AsyncIterator[str]:
    await run_seed(only=[SEED_SMALL_AOI])
    yield SEED_SMALL_AOI
    # Il DB è condiviso: un evento rimasto qui etichetta le celle di altri test.
    async with acquire() as conn:
        await conn.execute("DELETE FROM landslide_events WHERE id LIKE 'test-1061-%'")


async def test_solo_le_fonti_e_la_precisione_del_protocollo(aoi: str) -> None:
    async with acquire() as conn:
        ids = [
            r["id"]
            for r in await conn.fetch(
                "SELECT id FROM grid_cells WHERE aoi_id = $1 ORDER BY id LIMIT 5", aoi
            )
        ]
        for i, (source, accuracy) in enumerate(
            [
                ("franeitalia", "P1"),
                ("IR", "P0"),
                ("NR", "P10"),
                ("rer2023", "P1"),
                ("stampa", "P0"),
            ]
        ):
            await conn.execute(
                "INSERT INTO landslide_events (id, source, event_time, geographic_accuracy, geom)"
                " SELECT $1, $2, '2024-01-01Z', $3, centroid FROM grid_cells WHERE id = $4",
                f"test-1061-{i}",
                source,
                accuracy,
                ids[i],
            )
    region = await soil_landslides.load(aoi)
    assert region.dated == {ids[0], ids[1]}
    assert region.sources == {"franeitalia": 1, "IR": 1, "NR": 0}
