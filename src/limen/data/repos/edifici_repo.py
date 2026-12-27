"""``osm_edifici`` (migrazione 141): gli edifici sensibili di un comune (#1127).

I valori di OSM e le classi di Limen escono in due elenchi separati: hanno
licenze diverse. Nessun conto qui: lo fa chi mostra.
"""

from __future__ import annotations

from typing import Any

from limen.config.catalogo_dati import carica_catalogo
from limen.data.db import acquire


async def per_comune(istat_code: str) -> dict[str, Any] | None:
    """``None`` se il comune non esiste; ``disponibile`` falso se la tabella è vuota."""
    async with acquire() as conn:
        if not await conn.fetchval("SELECT 1 FROM comuni WHERE istat_code = $1", istat_code):
            return None
        caricato = await conn.fetchval("SELECT caricato FROM osm_edifici LIMIT 1")
        # Le griglie sono per regione: al confine un punto può stare in due
        # celle, e vale quella della regione del comune.
        edifici = await conn.fetch(
            """
            SELECT DISTINCT ON (e.kind, e.osm_type, e.osm_id)
                   e.kind, e.name, ST_X(e.geom) AS lon, ST_Y(e.geom) AS lat, g.id AS cell_id
            FROM comuni c
            JOIN osm_edifici e ON ST_Intersects(c.geom, e.geom)
            LEFT JOIN grid_cells g ON ST_Intersects(g.geom, e.geom)
            WHERE c.istat_code = $1
            ORDER BY e.kind, e.osm_type, e.osm_id, (g.aoi_id = c.aoi_id) DESC NULLS LAST, g.id
            """,
            istat_code,
        )
        classi = await conn.fetch(
            """
            SELECT cell_id, hazard_type::text AS hazard, class AS level,
                   (score IS NOT NULL AND COALESCE(measured, true)) AS measured
            FROM latest_risk
            WHERE cell_id = ANY($1::text[])
            ORDER BY cell_id, hazard_type
            """,
            sorted({r["cell_id"] for r in edifici if r["cell_id"] is not None}),
        )
    voce = carica_catalogo().voce("edifici_sensibili")
    fonte = {"licenza": voce.licenza, "attribuzione": voce.attribuzione}
    if caricato is None:
        return {"disponibile": False, "caricato": None, **fonte, "edifici": None, "classi": None}
    return {
        "disponibile": True,
        "caricato": caricato,
        **fonte,
        "edifici": [
            {
                "tipo": r["kind"],
                "nome": r["name"],
                "lon": r["lon"],
                "lat": r["lat"],
                "cell_id": r["cell_id"],
            }
            for r in edifici
        ],
        "classi": [dict(r) for r in classi],
    }


__all__ = ["per_comune"]
