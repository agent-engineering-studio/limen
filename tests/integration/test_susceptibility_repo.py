"""Le righe della suscettibilità senza IFFI dal database (#815): verità e strati."""

from __future__ import annotations

import pytest

from limen.cli.seed import run as run_seed
from limen.data.db import acquire
from limen.data.repos import susceptibility_repo as repo
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration


async def test_verita_iffi_ed_eventi_e_strati_per_cella(pg_pool: object) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    async with acquire() as conn:
        await conn.execute("TRUNCATE cell_static_factors CASCADE")
        # Il DB dei test è condiviso: le frane IFFI di altri test etichetterebbero le celle.
        await conn.execute("DELETE FROM iffi_landslides")
        await conn.execute("DELETE FROM landslide_events WHERE id LIKE 'test-815-%'")
        celle = await conn.fetch(
            # Celle interne: quelle di bordo hanno il centroide fuori dal poligono.
            "SELECT g.id FROM grid_cells g JOIN aoi a ON a.id = g.aoi_id "
            "WHERE g.aoi_id = $1 AND ST_Within(g.centroid, a.geom) ORDER BY g.id LIMIT 2",
            SEED_SMALL_AOI,
        )
        franosa, datata = str(celle[0]["id"]), str(celle[1]["id"])
        await conn.execute(
            "INSERT INTO cell_static_factors (cell_id, slope_deg, lithology, s_static, "
            "iffi_density_500) SELECT id, 22.0, 'argille', 0.4, 0.1 FROM grid_cells "
            "WHERE aoi_id = $1",
            SEED_SMALL_AOI,
        )
        await conn.execute(
            "INSERT INTO iffi_landslides (id, geom) "
            "SELECT 'test-815-a', ST_Buffer(centroid, 0.001) FROM grid_cells WHERE id = $1",
            franosa,
        )
        await conn.execute(
            "INSERT INTO landslide_events (id, source, event_time, geom) "
            "SELECT 'test-815-b', 'test', now(), centroid FROM grid_cells WHERE id = $1",
            datata,
        )

    assert await repo.iffi_count(SEED_SMALL_AOI) >= 1

    iffi = {r.cell_id: r for r in await repo.cells(SEED_SMALL_AOI, "iffi")}
    assert iffi[franosa].label is True
    assert iffi[datata].label is False
    r = iffi[franosa]
    assert r.factors.slope_deg == 22.0
    assert r.factors.lithology == "argille"
    assert r.factors.twi is None
    assert r.s_static == 0.4
    assert r.x > 1_000_000  # EPSG:3035, metri

    eventi = {r.cell_id: r.label for r in await repo.cells(SEED_SMALL_AOI, "events")}
    assert eventi[datata] is True
    assert eventi[franosa] is False

    cella = await repo.cell(franosa)
    assert cella is not None
    assert cella.aoi_id == SEED_SMALL_AOI
    assert cella.s_static == 0.4
    assert await repo.cell("nessuna") is None

    with pytest.raises(ValueError):
        await repo.cells(SEED_SMALL_AOI, "cronaca")
