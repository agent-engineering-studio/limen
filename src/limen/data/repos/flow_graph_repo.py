"""Il grafo di drenaggio per cella — migrazione 120 (#831).

Le letture sono per AOI e senza geometria pesante: un ``ST_Transform`` del
centroide di ogni cella (un punto) e nient'altro. Nessun ``ST_Union``, nessuna
intersezione: il grafo si costruisce in Python.
"""

from __future__ import annotations

from decimal import Decimal

from limen.core.geo_graph import GRAPH_VERSION, FlowEdge, GraphCell
from limen.data.db import acquire

#: Una regione grande (Sicilia, ~26.000 celle) si legge in pochi secondi; il
#: tetto è per un host lento, non per la regola.
_TIMEOUT_S = 600.0

_COLONNE = (
    "cell_id",
    "aoi_id",
    "downstream_cell_id",
    "outlet_cell_id",
    "drop_m",
    "distance_m",
    "flow_length_m",
    "upstream_cells",
    "node_lon",
    "node_lat",
    "node_channel",
    "graph_version",
)


async def load_cells(aoi_id: str) -> list[GraphCell]:
    """Le celle di ``aoi_id`` con indici, centroide (3035 e 4326) e quota."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT g.id, g.row_idx, g.col_idx,
                   ST_X(p.m) AS x, ST_Y(p.m) AS y,
                   ST_X(g.centroid) AS lon, ST_Y(g.centroid) AS lat,
                   f.elevation_m
              FROM grid_cells g
              LEFT JOIN cell_static_factors f ON f.cell_id = g.id
              CROSS JOIN LATERAL (SELECT ST_Transform(g.centroid, 3035) AS m) p
             WHERE g.aoi_id = $1
            """,
            aoi_id,
            timeout=_TIMEOUT_S,
        )
    return [
        GraphCell(
            cell_id=str(r["id"]),
            row=int(r["row_idx"]),
            col=int(r["col_idx"]),
            x=float(r["x"]),
            y=float(r["y"]),
            lon=float(r["lon"]),
            lat=float(r["lat"]),
            elevation_m=None if r["elevation_m"] is None else float(r["elevation_m"]),
        )
        for r in rows
    ]


async def replace_for_aoi(aoi_id: str, edges: list[FlowEdge]) -> int:
    """Sostituisce il grafo di ``aoi_id`` in una transazione: tutto o niente."""
    records = [
        (
            e.cell_id,
            aoi_id,
            e.downstream_cell_id,
            e.outlet_cell_id,
            e.drop_m,
            e.distance_m,
            e.flow_length_m,
            e.upstream_cells,
            Decimal(f"{e.node_lon:.4f}"),
            Decimal(f"{e.node_lat:.4f}"),
            e.node_channel,
            GRAPH_VERSION,
        )
        for e in edges
    ]
    async with acquire() as conn, conn.transaction():
        await conn.execute("DELETE FROM cell_flow_graph WHERE aoi_id = $1", aoi_id)
        if records:
            await conn.copy_records_to_table(
                "cell_flow_graph", records=records, columns=list(_COLONNE), timeout=_TIMEOUT_S
            )
    return len(records)


async def downstream_map(aoi_ids: list[str]) -> dict[str, str | None]:
    """``cella → cella a valle`` (``None`` per uno sbocco) per gli AOI dati."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT cell_id, downstream_cell_id FROM cell_flow_graph WHERE aoi_id = ANY($1)",
            aoi_ids,
            timeout=_TIMEOUT_S,
        )
    return {
        str(r["cell_id"]): None if r["downstream_cell_id"] is None else str(r["downstream_cell_id"])
        for r in rows
    }


async def upstream_cells(aoi_ids: list[str]) -> dict[str, int]:
    """L'area contribuente (in celle, esclusa la cella stessa) per gli AOI dati."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT cell_id, upstream_cells FROM cell_flow_graph WHERE aoi_id = ANY($1)",
            aoi_ids,
            timeout=_TIMEOUT_S,
        )
    return {str(r["cell_id"]): int(r["upstream_cells"]) for r in rows}


__all__ = ["downstream_map", "load_cells", "replace_for_aoi", "upstream_cells"]
