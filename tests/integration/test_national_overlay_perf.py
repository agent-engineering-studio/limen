"""Migrazione 138 e le letture del quadro nazionale contro PostGIS vero.

Le riscritture per la velocità non cambiano le risposte: le celle peggiori
lette da `latest_risk` sono quelle della vista, i riepiloghi in una scansione
sono quelli per pericolo, e le tile dei livelli perdono solo `cell_id`.
"""

from __future__ import annotations

import pytest

from limen.data.db import acquire
from limen.data.repos import situation_repo
from limen.mcp import tools

pytestmark = pytest.mark.integration

#: (x, pericolo, punteggio, classe, fattori): due celle a pari punteggio per
#: lo spareggio su `cell_id`, una senza tempo di ritorno («non misurata»).
_RIGHE = [
    (0, "landslide", 0.8, "High", "{}"),
    (1, "landslide", 0.8, "High", "{}"),
    (2, "landslide", 0.3, "Low", "{}"),
    (0, "flood", 0.5, "Moderate", '{"rain_observed_years": 12.5}'),
    (1, "flood", 0.1, "Low", "{}"),
]


async def _seed() -> None:
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, geom) VALUES ('it-test','Test', "
            "ST_Multi(ST_GeomFromText('POLYGON((15 40,15 41,17 41,17 40,15 40))',4326)))"
        )
        for i in range(3):
            x = 16.0 + i * 0.02
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) "
                "VALUES ($1,'it-test',0,$2, ST_GeomFromText($3,4326), 1.0)",
                f"it-test|0|{i}",
                i,
                f"POLYGON(({x} 40.66,{x} 40.67,{x + 0.01} 40.67,{x + 0.01} 40.66,{x} 40.66))",
            )
        for i, hazard, score, cls, factors in _RIGHE:
            await conn.execute(
                "INSERT INTO risk_assessments "
                "(cell_id, hazard_type, score, class, factors, computed_at, horizon, "
                " pipeline_version) "
                "VALUES ($1,$2::hazard_type,$3,$4,$5::jsonb, now(), 'now','v1')",
                f"it-test|0|{i}",
                hazard,
                score,
                cls,
                factors,
            )
        await conn.execute("SELECT rebuild_latest_risk()")


async def test_top_cells_match_the_view_with_ties(reset_db: None) -> None:
    await _seed()
    async with acquire() as conn:
        attese = await conn.fetch(
            "SELECT cell_id FROM mv_latest_risk WHERE risk_score IS NOT NULL "
            "AND hazard_type = 'landslide' ORDER BY risk_score DESC, cell_id"
        )
    top = await tools.top_risk_cells(limit=10, hazard="landslide")
    assert [c["cell_id"] for c in top] == [str(r["cell_id"]) for r in attese]
    assert [c["cell_id"] for c in top][:2] == ["it-test|0|0", "it-test|0|1"]
    assert await tools.top_risk_cells(limit=10, aoi_id="altrove", hazard="landslide") == []


async def test_one_scan_summaries_equal_the_per_hazard_ones(reset_db: None) -> None:
    await _seed()
    tutte = await tools.risk_summaries()
    for hazard in ("landslide", "flood", "wildfire"):
        assert tutte.get(hazard, []) == await tools.risk_summary(hazard=hazard)
    assert tutte["landslide"][0]["high_or_above"] == 2


async def test_unmeasured_cells_are_counted_apart(reset_db: None) -> None:
    """Un Moderato senza pioggia misurata è la sola predisposizione: non conta."""
    await _seed()
    async with acquire() as conn:
        await conn.execute(
            "UPDATE latest_risk SET measured = false "
            "WHERE hazard_type = 'flood' OR cell_id = 'it-test|0|0'"
        )
    tutte = await tools.risk_summaries()
    frane, alluvioni = tutte["landslide"][0], tutte["flood"][0]
    assert (frane["high_or_above"], frane["not_measured"], frane["cells_scored"]) == (1, 1, 3)
    assert (alluvioni["moderate"], alluvioni["not_measured"]) == (0, 2)
    assert alluvioni["max_score"] is None
    top = await tools.top_risk_cells(limit=10, hazard="landslide")
    assert [c["cell_id"] for c in top] == ["it-test|0|1", "it-test|0|2"]
    assert await tools.risk_summary(hazard="flood") == [alluvioni]


async def test_the_top_cells_index_is_usable(reset_db: None) -> None:
    await _seed()
    async with acquire() as conn, conn.transaction():
        # Su tre righe il planner sceglie la scansione: la si spegne per
        # vedere che l'ordine può venire dall'indice della 138.
        await conn.execute("SET LOCAL enable_seqscan = off")
        await conn.execute("SET LOCAL enable_sort = off")
        piano = await conn.fetch(
            "EXPLAIN SELECT r.cell_id FROM latest_risk r "
            "WHERE r.score IS NOT NULL AND r.hazard_type = 'landslide' "
            "ORDER BY r.score DESC, r.cell_id LIMIT 10"
        )
    assert "latest_risk_hazard_score_idx" in "\n".join(r[0] for r in piano)


async def test_overlay_tiles_keep_values_and_drop_the_cell_id(reset_db: None) -> None:
    await _seed()
    # La tile z12 che contiene le celle seminate (16.00-16.05 E, 40.66 N).
    z, x, y = 12, 2230, 1540
    async with acquire() as conn:
        envelope = await conn.fetchval(
            "SELECT ST_Intersects(ST_Transform(ST_TileEnvelope($1,$2,$3),4326), "
            "(SELECT ST_Collect(geom) FROM grid_cells))",
            z,
            x,
            y,
        )
        assert envelope, "la tile scelta deve contenere le celle"
        rarita = bytes(await conn.fetchval("SELECT rain_rarity_at($1,$2,$3)", z, x, y))
        fondo = bytes(await conn.fetchval("SELECT valley_height_at($1,$2,$3)", z, x, y))
        copertura = bytes(await conn.fetchval("SELECT data_coverage_at($1,$2,$3)", z, x, y))
    for tile in (rarita, fondo, copertura):
        assert tile
        assert b"it-test|0|" not in tile
        assert b"cell_id" not in tile
    assert b"years" in rarita and b"measured" in rarita
    assert b"height_m" in fondo and b"measured" in fondo
    assert b"share" in copertura and b"present" not in copertura


async def test_the_stamp_follows_the_latest_computation(reset_db: None) -> None:
    async with acquire() as conn:
        await conn.execute("DELETE FROM latest_risk")
    assert await situation_repo.read_stamp() is None
    await _seed()
    prima = await situation_repo.read_stamp()
    assert prima is not None
    async with acquire() as conn:
        await conn.execute(
            "UPDATE latest_risk SET computed_at = computed_at + interval '1 hour' "
            "WHERE cell_id = 'it-test|0|0' AND hazard_type = 'landslide'"
        )
    assert await situation_repo.read_stamp() != prima
