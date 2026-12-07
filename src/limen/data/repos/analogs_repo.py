"""Luoghi e firme d'innesco per la memoria degli eventi (#829). Sola lettura.

Il luogo di un comune è il suo punto interno (``comuni.centroid``), quello di
una cella il suo centroide, entrambi anche in EPSG:3035 per le distanze. La
predisposizione è la media sulle celle del comune della colonna scelta in
``config/analogs.yaml``; per l'incendio è il combustibile della tabella
``fuel`` di wildfire.yaml, letto dalla classe CORINE di ogni cella.

La firma d'innesco viene da ``fwi_state`` al nodo più vicino, sempre con un
intervallo di giorni chiuso: nessuna query senza limite di data.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Any

from limen.core.analogs import Place, Signature, StaticSource, TriggerWindow
from limen.core.models.hazard import HazardType
from limen.data.db import acquire

_LUOGHI_COMUNI = """
SELECT c.istat_code, c.aoi_id,
       ST_X(c.centroid) AS lon, ST_Y(c.centroid) AS lat,
       ST_X(ST_Transform(c.centroid, 3035)) AS x, ST_Y(ST_Transform(c.centroid, 3035)) AS y
FROM comuni c
WHERE c.istat_code = ANY($1::text[])
"""

_LUOGO_CELLA = """
SELECT g.id, g.aoi_id, cc.istat_code,
       ST_X(g.centroid) AS lon, ST_Y(g.centroid) AS lat,
       ST_X(ST_Transform(g.centroid, 3035)) AS x, ST_Y(ST_Transform(g.centroid, 3035)) AS y,
       sf.s_static, sf.flood_hazard_norm, sf.landuse_code
FROM grid_cells g
LEFT JOIN cell_static_factors sf ON sf.cell_id = g.id
LEFT JOIN LATERAL (
    SELECT istat_code FROM cell_comune_tutte t WHERE t.cell_id = g.id ORDER BY istat_code LIMIT 1
) cc ON true
WHERE g.id = $1
"""

# La colonna viene da un Literal validato (StaticSource), mai dall'utente.
_MEDIA_COMUNI = """
SELECT t.istat_code, avg(sf.{colonna}) AS valore
FROM cell_comune_tutte t
JOIN cell_static_factors sf ON sf.cell_id = t.cell_id
WHERE t.istat_code = ANY($1::text[]) AND sf.{colonna} IS NOT NULL
GROUP BY t.istat_code
"""

_USI_COMUNI = """
SELECT t.istat_code, sf.landuse_code, count(*) AS celle
FROM cell_comune_tutte t
JOIN cell_static_factors sf ON sf.cell_id = t.cell_id
WHERE t.istat_code = ANY($1::text[]) AND sf.landuse_code IS NOT NULL
GROUP BY t.istat_code, sf.landuse_code
"""

_FIRME = """
WITH q AS (
    SELECT * FROM unnest($1::float8[], $2::float8[], $3::date[]) WITH ORDINALITY
        AS t(lon, lat, ultimo, i)
)
SELECT q.i, s.pioggia, s.giorni_pioggia, s.antecedente, s.giorni_antecedente, s.fwi
FROM q
LEFT JOIN LATERAL (
    SELECT f.node_lon, f.node_lat FROM fwi_state f
    WHERE f.day = q.ultimo
      AND f.node_lon BETWEEN (q.lon - $4)::numeric AND (q.lon + $4)::numeric
      AND f.node_lat BETWEEN (q.lat - $4)::numeric AND (q.lat + $4)::numeric
    ORDER BY (f.node_lon::float8 - q.lon) ^ 2 + (f.node_lat::float8 - q.lat) ^ 2
    LIMIT 1
) n ON true
LEFT JOIN LATERAL (
    SELECT sum(f.rain_24h_mm) FILTER (WHERE f.day > q.ultimo - $5::int) AS pioggia,
           count(f.rain_24h_mm) FILTER (WHERE f.day > q.ultimo - $5::int) AS giorni_pioggia,
           sum(f.rain_24h_mm) FILTER (WHERE f.day <= q.ultimo - $5::int) AS antecedente,
           count(f.rain_24h_mm) FILTER (WHERE f.day <= q.ultimo - $5::int)
               AS giorni_antecedente,
           max(f.fwi) FILTER (WHERE f.day = q.ultimo) AS fwi
    FROM fwi_state f
    WHERE f.node_lon = n.node_lon AND f.node_lat = n.node_lat
      AND f.day > q.ultimo - ($5::int + $6::int) AND f.day <= q.ultimo
) s ON true
ORDER BY q.i
"""


def _fuel_medio(usi: Sequence[tuple[str, int]]) -> float | None:
    from limen.core.scoring.regional_thresholds import WildfireThresholds, load_hazard_thresholds

    soglie = load_hazard_thresholds(HazardType.WILDFIRE)
    if not isinstance(soglie, WildfireThresholds):
        raise TypeError(f"wildfire needs WildfireThresholds, got {type(soglie).__name__}")
    celle = sum(n for _, n in usi)
    if celle == 0:
        return None
    return sum(soglie.fuel.for_code(codice) * n for codice, n in usi) / celle


async def _statico_comuni(conn: Any, istat: list[str], fonte: StaticSource) -> dict[str, float]:
    if fonte == "fuel":
        usi: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for r in await conn.fetch(_USI_COMUNI, istat):
            usi[r["istat_code"]].append((r["landuse_code"], int(r["celle"])))
        medi = {k: _fuel_medio(v) for k, v in usi.items()}
        return {k: v for k, v in medi.items() if v is not None}
    righe = await conn.fetch(_MEDIA_COMUNI.format(colonna=fonte), istat)
    return {r["istat_code"]: float(r["valore"]) for r in righe}


async def comune_places(istat: Sequence[str], fonte: StaticSource) -> dict[str, Place]:
    """Il luogo e la predisposizione media di ogni comune chiesto che esiste."""
    codici = sorted(set(istat))
    if not codici:
        return {}
    async with acquire() as conn, conn.transaction(readonly=True):
        righe = await conn.fetch(_LUOGHI_COMUNI, codici)
        statico = await _statico_comuni(conn, codici, fonte)
    return {
        r["istat_code"]: Place(
            region=r["aoi_id"],
            x_m=float(r["x"]),
            y_m=float(r["y"]),
            lon=float(r["lon"]),
            lat=float(r["lat"]),
            static=statico.get(r["istat_code"]),
            istat=r["istat_code"],
        )
        for r in righe
    }


async def cell_place(cell_id: str, fonte: StaticSource) -> Place | None:
    """Il luogo e la predisposizione di una cella, ``None`` se la cella non c'è."""
    async with acquire() as conn, conn.transaction(readonly=True):
        r = await conn.fetchrow(_LUOGO_CELLA, cell_id)
    if r is None:
        return None
    if fonte == "fuel":
        statico = None if r["landuse_code"] is None else _fuel_medio([(r["landuse_code"], 1)])
    else:
        grezzo = r[fonte]
        statico = None if grezzo is None else float(grezzo)
    return Place(
        region=r["aoi_id"],
        x_m=float(r["x"]),
        y_m=float(r["y"]),
        lon=float(r["lon"]),
        lat=float(r["lat"]),
        static=statico,
        istat=r["istat_code"],
    )


def node_radius_deg() -> float:
    """Metà diagonale di una maglia del reticolo FWI: il nodo più vicino ci sta sempre."""
    from limen.core.scoring.regional_thresholds import WildfireThresholds, load_hazard_thresholds

    soglie = load_hazard_thresholds(HazardType.WILDFIRE)
    if not isinstance(soglie, WildfireThresholds):
        raise TypeError(f"wildfire needs WildfireThresholds, got {type(soglie).__name__}")
    return soglie.fwi.node_spacing_deg * math.sqrt(2) / 2 + 1e-6


async def signatures(
    points: Sequence[tuple[float, float, date]], w: TriggerWindow
) -> list[Signature]:
    """La firma d'innesco di ogni punto, fino al suo ultimo giorno letto compreso.

    Una somma vale solo se ogni giorno della finestra ha la sua pioggia: una
    finestra bucata è ``None`` (non archiviata), non una pioggia più bassa.
    """
    if not points:
        return []
    async with acquire() as conn, conn.transaction(readonly=True):
        righe = await conn.fetch(
            _FIRME,
            [p[0] for p in points],
            [p[1] for p in points],
            [p[2] for p in points],
            node_radius_deg(),
            w.accumulation_days,
            w.antecedent_days,
        )
    out: list[Signature] = []
    for r in righe:
        pioggia = r["pioggia"] if r["giorni_pioggia"] == w.accumulation_days else None
        antecedente = (
            r["antecedente"]
            if w.antecedent_days > 0 and r["giorni_antecedente"] == w.antecedent_days
            else None
        )
        out.append(
            Signature(
                rain_mm=None if pioggia is None else float(pioggia),
                antecedent_mm=None if antecedente is None else float(antecedente),
                fwi=None if r["fwi"] is None else float(r["fwi"]),
            )
        )
    return out


__all__ = ["cell_place", "comune_places", "node_radius_deg", "signatures"]
