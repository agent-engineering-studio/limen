"""Il grafo di drenaggio contro un Postgres vero, su un AOI piccolo (#831)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import asyncpg
import pytest

from limen.cli import build_graph, measure_graph
from limen.cli.seed import run as run_seed
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import flow_graph_repo, misure_repo
from limen.integrations.static_bootstrap.fingerprint import SOURCE
from limen.integrations.static_bootstrap.orchestrator import compute_flow_graph_for_aoi
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration


async def _quote_sintetiche() -> None:
    """Una quota che scende verso sud e verso la colonna di mezzo: una valle."""
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO cell_static_factors (cell_id) SELECT id FROM grid_cells
             WHERE aoi_id = $1 ON CONFLICT (cell_id) DO NOTHING
            """,
            SEED_SMALL_AOI,
        )
        await conn.execute(
            """
            WITH m AS (SELECT avg(col_idx) AS c FROM grid_cells WHERE aoi_id = $1)
            UPDATE cell_static_factors f
               SET elevation_m = 500 + 3 * abs(g.col_idx - m.c) + 2 * g.row_idx
              FROM grid_cells g, m
             WHERE g.id = f.cell_id AND g.aoi_id = $1
            """,
            SEED_SMALL_AOI,
        )


async def test_the_graph_is_built_stored_and_rebuilt_identically(
    reset_db: None, pg_pool: object
) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    await _quote_sintetiche()

    scritte = await compute_flow_graph_for_aoi(SEED_SMALL_AOI)
    async with acquire() as conn:
        celle = await conn.fetchval(
            "SELECT count(*) FROM grid_cells WHERE aoi_id = $1", SEED_SMALL_AOI
        )
        prima = await conn.fetch("SELECT * FROM cell_flow_graph ORDER BY cell_id")
        sbocchi = await conn.fetch(
            "SELECT upstream_cells FROM cell_flow_graph WHERE downstream_cell_id IS NULL"
        )
        orfani = await conn.fetchval(
            """
            SELECT count(*) FROM cell_flow_graph a
             WHERE a.downstream_cell_id IS NOT NULL AND NOT EXISTS (
                   SELECT 1 FROM cell_flow_graph b WHERE b.cell_id = a.downstream_cell_id)
            """
        )
    assert scritte == celle
    assert orfani == 0
    assert sum(int(r["upstream_cells"]) + 1 for r in sbocchi) == celle
    assert any(r["node_channel"] for r in prima)

    await compute_flow_graph_for_aoi(SEED_SMALL_AOI)
    async with acquire() as conn:
        dopo = await conn.fetch("SELECT * FROM cell_flow_graph ORDER BY cell_id")

    def senza_data(righe: list[asyncpg.Record]) -> list[dict[str, object]]:
        return [{k: v for k, v in dict(r).items() if k != "built_at"} for r in righe]

    assert senza_data(dopo) == senza_data(prima)
    assert len(await flow_graph_repo.downstream_map([SEED_SMALL_AOI])) == celle


async def test_the_step_is_skipped_on_a_second_run_with_the_same_dem(
    reset_db: None, pg_pool: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    await _quote_sintetiche()
    # reset_db non svuota dataset_versions: l'impronta del test prima farebbe
    # saltare già la prima corsa.
    async with acquire() as conn:
        await conn.execute("DELETE FROM dataset_versions WHERE source = $1", SOURCE)
    raster = tmp_path / "dtm.tif"
    raster.write_bytes(b"x" * 64)
    monkeypatch.setenv("LIMEN_DEM_RASTER", str(raster))

    primo = await build_graph.build_for_aoi(SEED_SMALL_AOI, force=False)
    secondo = await build_graph.build_for_aoi(SEED_SMALL_AOI, force=False)

    assert primo.outcomes[-1].ran is True, primo.outcomes
    assert secondo.outcomes[-1].reason == "sorgente invariata", secondo.outcomes


async def test_measure_graph_writes_markdown_and_json_for_landslides(
    reset_db: None, pg_pool: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    await _quote_sintetiche()
    await compute_flow_graph_for_aoi(SEED_SMALL_AOI)
    async with acquire() as conn:
        await conn.execute("DELETE FROM landslide_events WHERE source = 'test-831'")
        await conn.execute(
            """
            INSERT INTO landslide_events (id, source, event_time, geom)
            SELECT 'test-831-' || g.id, 'test-831', '2025-03-01T12:00Z', g.centroid
              FROM grid_cells g JOIN cell_flow_graph f ON f.cell_id = g.id
             WHERE g.aoi_id = $1 ORDER BY f.upstream_cells DESC LIMIT 3
            """,
            SEED_SMALL_AOI,
        )
    verita = await misure_repo.verita_aoi(
        HazardType.LANDSLIDE,
        SEED_SMALL_AOI,
        dal=measure_graph.period("2025-2025")[0],
        al=measure_graph.period("2025-2025")[1],
        copertura=0.0,
    )
    assert sum(v.positiva for v in verita) == 3

    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path))
    args = argparse.Namespace(
        hazard="landslide",
        aoi=[SEED_SMALL_AOI],
        value="elevation_m",
        estimate="2024-2024",
        verify="2025-2025",
        coverage=None,
    )
    try:
        assert await measure_graph.run(args) == 0
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM landslide_events WHERE source = 'test-831'")
    doc = json.loads((tmp_path / "measure_graph_landslide_elevation_m.json").read_text())
    verifica = next(v for k, v in doc["periods"].items() if k.startswith("verify"))
    assert {r["feature"] for r in verifica} == set(measure_graph.FEATURES)
    assert (tmp_path / "measure_graph_landslide_elevation_m.md").exists()
