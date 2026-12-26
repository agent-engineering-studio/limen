"""Le frane datate di ``limen soil-landslides`` (#1061), contro un Postgres vero."""

from __future__ import annotations

import pytest

from limen.cli import soil_landslides
from limen.cli.seed import run as run_seed
from limen.data.db import acquire
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration


async def test_solo_le_fonti_e_la_precisione_del_protocollo(reset_db: None) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    async with acquire() as conn:
        ids = [
            r["id"]
            for r in await conn.fetch(
                "SELECT id FROM grid_cells WHERE aoi_id = $1 ORDER BY id LIMIT 5", SEED_SMALL_AOI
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
                f"e{i}",
                source,
                accuracy,
                ids[i],
            )
    region = await soil_landslides.load(SEED_SMALL_AOI)
    assert region.dated == {ids[0], ids[1]}
    assert region.sources == {"franeitalia": 1, "IR": 1, "NR": 0}
