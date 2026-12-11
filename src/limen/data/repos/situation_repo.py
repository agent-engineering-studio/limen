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
from datetime import datetime, timedelta
from typing import Any

from limen.data.db import acquire

#: Per pericolo abilitato: le celle, quante senza il dato, l'ultimo calcolo e la
#: cella peggiore **misurata**, in una sola passata su ``latest_risk`` (prima
#: erano due letture con lo stesso join: una per i conteggi, una per la peggiore).
#: ``{filtro}`` è ``g.id = $1`` o ``g.aoi_id = $1``, scelto qui sotto.
_CORRENTE = """
SELECT h.hazard::text AS hazard,
       count(*) AS cells,
       count(*) FILTER (
           WHERE lr.cell_id IS NULL OR lr.score IS NULL OR lr.measured IS FALSE
       ) AS unmeasured_cells,
       max(lr.computed_at) AS computed_at,
       max(lr.score) FILTER (
           WHERE lr.score IS NOT NULL AND lr.measured IS NOT FALSE
       ) AS worst_score,
       (array_agg(lr.class ORDER BY lr.score DESC, lr.cell_id) FILTER (
           WHERE lr.score IS NOT NULL AND lr.measured IS NOT FALSE
       ))[1] AS worst_class
FROM grid_cells g
CROSS JOIN hazards h
LEFT JOIN latest_risk lr ON lr.cell_id = g.id AND lr.hazard_type = h.hazard
WHERE {filtro} AND h.enabled
GROUP BY 1
"""

#: L'ultima corsa, le righe non misurate e il picco previsto sulle sole righe
#: misurate (come la previsione del comune), in una sola passata su
#: ``latest_forecast``: con il meteo giù la tabella ha milioni di righe.
_PREVISIONE = """
SELECT lf.hazard_type::text AS hazard,
       max(lf.run_at) AS run_at,
       count(*) FILTER (WHERE lf.measured IS FALSE) AS unmeasured,
       max(lf.score) FILTER (WHERE lf.measured IS NOT FALSE) AS peak_score,
       (array_agg(lf.class ORDER BY lf.score DESC, lf.horizon_h, lf.cell_id)
           FILTER (WHERE lf.measured IS NOT FALSE))[1] AS peak_class,
       (array_agg(lf.horizon_h ORDER BY lf.score DESC, lf.horizon_h, lf.cell_id)
           FILTER (WHERE lf.measured IS NOT FALSE))[1] AS peak_horizon_h,
       (array_agg(lf.target_at ORDER BY lf.score DESC, lf.horizon_h, lf.cell_id)
           FILTER (WHERE lf.measured IS NOT FALSE))[1] AS peak_target_at
FROM latest_forecast lf
JOIN grid_cells g ON g.id = lf.cell_id
WHERE {filtro} AND lf.target_at > now()
GROUP BY 1
"""


#: Le impronte delle cache arrotondano l'ultimo calcolo a questo passo: uno
#: sweep scrive le regioni una dopo l'altra per molti minuti, e con l'istante
#: esatto ogni richiesta trovava un'impronta nuova e ricalcolava (report
#: nazionale 8-25 s anche ripetuto). La scadenza delle voci resta il limite.
_STAMP_BIN = timedelta(minutes=15)


async def latest_computed_at() -> datetime | None:
    """L'ora dell'ultimo calcolo scritto in ``latest_risk``, da qualunque sweep,
    arrotondata a :data:`_STAMP_BIN`: legge l'indice ``latest_risk_computed_idx``,
    non la tabella."""
    async with acquire() as conn:
        value = await conn.fetchval(
            "SELECT date_bin($1::interval, max(computed_at), TIMESTAMPTZ '2000-01-01')"
            " FROM latest_risk",
            _STAMP_BIN,
        )
    return value if isinstance(value, datetime) else None


async def read_stamp() -> str | None:
    """L'impronta di ciò che le letture aggregate mostrano: l'ultimo calcolo
    in ``latest_risk`` (indice, arrotondato a :data:`_STAMP_BIN`), l'ultimo
    rinfresco di ``mv_comune_risk`` (debounce di 5 min dopo lo sweep) e l'ultima
    corsa previsionale (``latest_forecast``, poche migliaia di righe). Cambia una
    delle tre ⇒ cambia l'impronta. ``None`` se non c'è ancora nessun calcolo."""
    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT (SELECT date_bin($1::interval, max(computed_at),
                                    TIMESTAMPTZ '2000-01-01')
                      FROM latest_risk) AS risk,
                   (SELECT refreshed_at FROM mv_refresh_state
                     WHERE view_name = 'mv_latest_risk') AS rollup,
                   (SELECT max(run_at) FROM latest_forecast) AS forecast
            """,
            _STAMP_BIN,
        )
    if row is None or row["risk"] is None:
        return None
    return "|".join(
        v.isoformat() if isinstance(v, datetime) else "-"
        for v in (row["risk"], row["rollup"], row["forecast"])
    )


async def _per_pericolo(conn: Any, filtro: str, key: str) -> dict[str, Any]:
    corrente = await conn.fetch(_CORRENTE.format(filtro=filtro), key)
    previsione = await conn.fetch(_PREVISIONE.format(filtro=filtro), key)
    hazards: dict[str, dict[str, Any]] = {}
    for r in corrente:
        measured = r["worst_score"] is not None
        hazards[str(r["hazard"])] = {
            "measured": measured,
            "class": str(r["worst_class"]) if measured else None,
            "score": round(float(r["worst_score"]), 3) if measured else None,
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
    forecast: dict[str, dict[str, Any]] = {}
    for r in previsione:
        hazard = str(r["hazard"])
        t = timing.setdefault(
            hazard,
            {"computed_at": None, "forecast_run_at": None, "forecast_unmeasured_cells": 0},
        )
        t["forecast_run_at"] = r["run_at"]
        t["forecast_unmeasured_cells"] = int(r["unmeasured"])
        if r["peak_score"] is not None:
            forecast[hazard] = {
                "score": round(float(r["peak_score"]), 3),
                "class": str(r["peak_class"]),
                "horizon_h": int(r["peak_horizon_h"]),
                "target_at": r["peak_target_at"].isoformat(),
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
