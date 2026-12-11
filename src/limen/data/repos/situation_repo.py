"""Le righe della situazione di una cella o di una regione (AOI), #768 / #618.

Stessa materia del comune (``comune_risk.comune_detail`` e ``comune_timing``),
letta per un'altra area: lo stato attuale da ``latest_risk``, la previsione da
``latest_forecast``. Solo letture, nessun numero nuovo: la classe e il
punteggio sono quelli della cella peggiore **misurata**, le celle senza il
dato si contano a parte («non misurato» non è «nessun pericolo»).

Un pericolo abilitato senza riga per la cella è non misurato: la cella non è
mai stata valutata, e dirlo calmo sarebbe l'errore rassicurante (#143).
"""

from __future__ import annotations

import json
import math
from typing import Any

from limen.data.db import acquire

#: Per pericolo abilitato: le celle, quante senza il dato, l'ultimo calcolo.
#: ``{filtro}`` è ``g.id = $1`` o ``g.aoi_id = $1``, scelto qui sotto.
_CORRENTE = """
SELECT h.hazard::text AS hazard,
       count(*) AS cells,
       count(*) FILTER (
           WHERE lr.cell_id IS NULL OR lr.score IS NULL OR lr.measured IS FALSE
       ) AS unmeasured_cells,
       max(lr.computed_at) AS computed_at
FROM grid_cells g
CROSS JOIN hazards h
LEFT JOIN latest_risk lr ON lr.cell_id = g.id AND lr.hazard_type = h.hazard
WHERE {filtro} AND h.enabled
GROUP BY 1
"""

_PEGGIORE = """
SELECT DISTINCT ON (lr.hazard_type) lr.hazard_type::text AS hazard, lr.score, lr.class
FROM latest_risk lr
JOIN grid_cells g ON g.id = lr.cell_id
JOIN hazards h ON h.hazard = lr.hazard_type AND h.enabled
WHERE {filtro} AND lr.score IS NOT NULL AND COALESCE(lr.measured, true)
ORDER BY lr.hazard_type, lr.score DESC, lr.cell_id
"""

#: Il picco previsto sulle sole righe misurate, come la previsione del comune.
_PICCO = """
SELECT DISTINCT ON (lf.hazard_type) lf.hazard_type::text AS hazard,
       lf.score, lf.class, lf.horizon_h, lf.target_at
FROM latest_forecast lf
JOIN grid_cells g ON g.id = lf.cell_id
WHERE {filtro} AND lf.target_at > now() AND lf.measured IS NOT FALSE
ORDER BY lf.hazard_type, lf.score DESC, lf.horizon_h
"""

_CORSA = """
SELECT lf.hazard_type::text AS hazard, max(lf.run_at) AS run_at,
       count(*) FILTER (WHERE lf.measured IS FALSE) AS unmeasured
FROM latest_forecast lf
JOIN grid_cells g ON g.id = lf.cell_id
WHERE {filtro} AND lf.target_at > now()
GROUP BY 1
"""


async def _per_pericolo(conn: Any, filtro: str, key: str) -> dict[str, Any]:
    corrente = await conn.fetch(_CORRENTE.format(filtro=filtro), key)
    peggiori = {str(r["hazard"]): r for r in await conn.fetch(_PEGGIORE.format(filtro=filtro), key)}
    picchi = await conn.fetch(_PICCO.format(filtro=filtro), key)
    corse = await conn.fetch(_CORSA.format(filtro=filtro), key)
    hazards: dict[str, dict[str, Any]] = {}
    for r in corrente:
        hazard = str(r["hazard"])
        p = peggiori.get(hazard)
        hazards[hazard] = {
            "measured": p is not None,
            "class": str(p["class"]) if p is not None else None,
            "score": round(float(p["score"]), 3) if p is not None else None,
            "cells": int(r["cells"]),
            "unmeasured_cells": int(r["unmeasured_cells"]),
        }
    timing: dict[str, dict[str, Any]] = {
        str(r["hazard"]): {
            "computed_at": r["computed_at"],
            "forecast_run_at": None,
            "forecast_unmeasured_cells": 0,
        }
        for r in corrente
    }
    for r in corse:
        t = timing.setdefault(
            str(r["hazard"]),
            {"computed_at": None, "forecast_run_at": None, "forecast_unmeasured_cells": 0},
        )
        t["forecast_run_at"] = r["run_at"]
        t["forecast_unmeasured_cells"] = int(r["unmeasured"])
    forecast = {
        str(r["hazard"]): {
            "score": round(float(r["score"]), 3),
            "class": str(r["class"]),
            "horizon_h": int(r["horizon_h"]),
            "target_at": r["target_at"].isoformat(),
        }
        for r in picchi
    }
    return {"hazards": hazards, "forecast": forecast, "timing": timing}


async def cell_situation(cell_id: str) -> dict[str, Any] | None:
    """La cella, il suo poligono e lo stato per pericolo; ``None`` se non c'è."""
    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT g.id, g.aoi_id,
                   ST_X(g.centroid) AS lon, ST_Y(g.centroid) AS lat,
                   ST_AsGeoJSON(g.geom, 5) AS geojson
            FROM grid_cells g
            WHERE g.id = $1
            """,
            cell_id,
        )
        if row is None:
            return None
        stato = await _per_pericolo(conn, "g.id = $1", cell_id)
    geometria = json.loads(row["geojson"])
    anello = geometria["coordinates"][0] if geometria["type"] == "Polygon" else None
    return {
        "id": str(row["id"]),
        "aoi_id": str(row["aoi_id"]),
        "lon": round(float(row["lon"]), 5),
        "lat": round(float(row["lat"]), 5),
        "polygon": anello,
        **stato,
    }


async def aoi_situation(aoi_id: str) -> dict[str, Any] | None:
    """La regione, il cerchio che la contiene e lo stato per pericolo; ``None`` se non c'è.

    Il cerchio, non il poligono: il confine di una regione pesa centinaia di
    kB. Raggio in EPSG:3035, arrotondato per eccesso al decimo di km: in LAEA
    le distanze dal centro della proiezione si accorciano di meno dell'1 %, quindi
    il cerchio è l'area della regione per un CAP, non un suo contenitore esatto
    al chilometro. Calcolato sull'inviluppo convesso, che dà lo stesso cerchio
    con molti meno vertici.
    """
    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT a.id, a.name,
                   ST_X(ST_Transform(b.center, 4326)) AS lon,
                   ST_Y(ST_Transform(b.center, 4326)) AS lat,
                   b.radius AS radius_m
            FROM aoi a,
                 LATERAL ST_MinimumBoundingRadius(ST_ConvexHull(ST_Transform(a.geom, 3035))) b
            WHERE a.id = $1
            """,
            aoi_id,
        )
        if row is None:
            return None
        stato = await _per_pericolo(conn, "g.aoi_id = $1", aoi_id)
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "circle": {
            "lon": round(float(row["lon"]), 5),
            "lat": round(float(row["lat"]), 5),
            "radius_km": max(math.ceil(float(row["radius_m"]) / 100) / 10, 0.1),
        },
        **stato,
    }
