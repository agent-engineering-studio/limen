"""Le righe per la suscettibilità senza IFFI (#815), in sola lettura.

Una riga per cella della regione: centroide in EPSG:3035 (i blocchi della
validazione sono in metri), gli strati che il modello legge, ``s_static``,
``iffi_density_500`` e la verità:

* ``iffi``: la cella tocca un poligono o un punto dell'inventario IFFI;
* ``events``: la cella contiene una frana datata di ``landslide_events``
  (e-ITALICA, FraneItalia, …), indipendente da IFFI, letta attraverso
  ``event_corrections`` (doppioni e comuni corretti).
"""

from __future__ import annotations

from dataclasses import dataclass

import asyncpg

from limen.core.susceptibility_validation import CellFactors, CellRow
from limen.data.db import acquire
from limen.data.repos.catalogo_verita_repo import landslide_overlay, overlaid

#: Una regione grande, con l'intersezione IFFI per cella, esce dal timeout di default.
_TIMEOUT_S = 1800.0

TRUTHS = {
    "iffi": """
        EXISTS (SELECT 1 FROM iffi_landslides i
                 WHERE i.geom && g.geom AND ST_Intersects(i.geom, g.geom))
    """,
    "events": """
        EXISTS (SELECT 1 FROM landslide_events e
                 WHERE e.geom && g.geom AND ST_Intersects(g.geom, e.geom))
    """,
}


def _factors(r: asyncpg.Record) -> CellFactors:
    return CellFactors(
        slope_deg=None if r["slope_deg"] is None else float(r["slope_deg"]),
        lithology=r["lithology"],
        landuse_code=r["landuse_code"],
        twi=None if r["twi"] is None else float(r["twi"]),
    )


async def iffi_count(aoi_id: str) -> int:
    """Quante voci IFFI cadono nella regione: zero vuol dire niente da confrontare."""
    async with acquire() as conn:
        n = await conn.fetchval(
            """
            SELECT count(*) FROM iffi_landslides i JOIN aoi a ON i.geom && a.geom
             WHERE a.id = $1 AND ST_Intersects(i.geom, a.geom)
            """,
            aoi_id,
            timeout=_TIMEOUT_S,
        )
    return int(n or 0)


async def cells(aoi_id: str, truth: str) -> list[CellRow]:
    """Ogni cella della regione con strati, S, densità IFFI ed etichetta."""
    if truth not in TRUTHS:
        raise ValueError(f"verità sconosciuta: {truth!r} (ammesse: {', '.join(TRUTHS)})")
    extra: list[object] = []
    label = TRUTHS[truth]
    if truth == "events":
        label, extra = overlaid(label, await landslide_overlay(), 2)
    # `truth` è una chiave di TRUTHS: l'interpolazione non porta testo dall'esterno.
    sql = f"""
        SELECT g.id,
               ST_X(ST_Transform(g.centroid, 3035)) AS x,
               ST_Y(ST_Transform(g.centroid, 3035)) AS y,
               f.slope_deg, f.lithology, f.landuse_code, f.twi,
               f.s_static, f.iffi_density_500,
               {label} AS label
          FROM grid_cells g
          LEFT JOIN cell_static_factors f ON f.cell_id = g.id
         WHERE g.aoi_id = $1
         ORDER BY g.id
    """
    async with acquire() as conn:
        rows = await conn.fetch(sql, aoi_id, *extra, timeout=_TIMEOUT_S)
    return [
        CellRow(
            cell_id=str(r["id"]),
            x=float(r["x"]),
            y=float(r["y"]),
            factors=_factors(r),
            s_static=None if r["s_static"] is None else float(r["s_static"]),
            iffi_density=None if r["iffi_density_500"] is None else float(r["iffi_density_500"]),
            label=bool(r["label"]),
        )
        for r in rows
    ]


@dataclass(frozen=True, slots=True)
class CellStatic:
    aoi_id: str
    factors: CellFactors
    s_static: float | None


async def cell(cell_id: str) -> CellStatic | None:
    """La regione, gli strati e la S di una cella; ``None`` se la cella non c'è."""
    async with acquire() as conn:
        r = await conn.fetchrow(
            """
            SELECT g.aoi_id, f.slope_deg, f.lithology, f.landuse_code, f.twi, f.s_static
              FROM grid_cells g
              LEFT JOIN cell_static_factors f ON f.cell_id = g.id
             WHERE g.id = $1
            """,
            cell_id,
        )
    if r is None:
        return None
    return CellStatic(
        aoi_id=str(r["aoi_id"]),
        factors=_factors(r),
        s_static=None if r["s_static"] is None else float(r["s_static"]),
    )
