"""Le letture di ``limen cycle``.

Un errore qui risale, invece di diventare un elenco vuoto: «non riesco a
leggere» non deve sembrare «il worker è spento».
"""

from __future__ import annotations

from datetime import datetime

from limen.data.db import acquire


async def quote_misurate() -> dict[tuple[str, str], float]:
    """Per (regione, pericolo) la quota di celle misurate nell'ultima valutazione."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT g.aoi_id, l.hazard_type::text AS pericolo,
                   avg((l.measured IS NOT FALSE)::int)::float8 AS quota
            FROM latest_risk l JOIN grid_cells g ON g.id = l.cell_id
            GROUP BY 1, 2
            """
        )
    return {(r["aoi_id"], r["pericolo"]): r["quota"] for r in righe}


async def comuni_indietro() -> list[tuple[str, str]]:
    """(regione, pericolo) con il riepilogo per comune più vecchio delle celle.

    Vale anche da segno di uno sweep in corso: il riepilogo si allinea alla fine.
    """
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            WITH celle AS (
                SELECT g.aoi_id, l.hazard_type, max(l.computed_at) AS quando
                FROM latest_risk l JOIN grid_cells g ON g.id = l.cell_id
                GROUP BY 1, 2
            ), comuni AS (
                SELECT aoi_id, hazard_type, max(computed_at) AS quando
                FROM mv_comune_risk WHERE computed_at IS NOT NULL
                GROUP BY 1, 2
            )
            SELECT c.aoi_id, c.hazard_type::text AS pericolo
            FROM celle c LEFT JOIN comuni m USING (aoi_id, hazard_type)
            WHERE m.quando IS NULL OR m.quando < c.quando
            ORDER BY 1, 2
            """
        )
    return [(r["aoi_id"], r["pericolo"]) for r in righe]


async def allerte_calcolate() -> dict[tuple[str, int], datetime]:
    """Per (pericolo, orizzonte) quando è stata scritta l'ultima allerta per comune."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT hazard_type::text AS pericolo, horizon_h, max(computed_at) AS quando
            FROM comune_alerts
            WHERE day >= CURRENT_DATE - 1
            GROUP BY 1, 2
            """
        )
    return {(r["pericolo"], r["horizon_h"]): r["quando"] for r in righe}
