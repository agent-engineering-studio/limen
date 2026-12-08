"""Le evidenze satellitari dietro le righe del catalogo degli eventi veri (#830). Sola lettura.

Le chiavi sono quelle di ``catalogo_verita_repo``: per EMS l'attivazione e il
comune (``EMSR762:077014``), per EFFIS l'id del perimetro. Qui si leggono solo
le colonne che la qualità usa: tempi, immagini (``attributes.made_from``,
scritto dall'ingest EMS dalla #830; prima non c'era), il vaglio radar di
``ems_verdetti``, area e hotspot FIRMS dei perimetri. Il giudizio è in
:mod:`limen.core.eo_quality`.
"""

from __future__ import annotations

import json
from typing import Any

from limen.core.eo_quality import EoObservation, effis_observation, ems_observation
from limen.data.db import acquire

_SQL_EMS = """
SELECT coalesce(f.activation_code, f.id) || ':' || c.istat_code AS chiave,
       min(f.event_time) AS event_time,
       min(f.observed_time) AS observed_time,
       jsonb_agg(DISTINCT m.img) FILTER (WHERE m.img IS NOT NULL) AS made_from,
       bool_or(v.verdict = 'to check') AS to_check,
       bool_or(v.independent = false) AS same_image,
       bool_or(v.independent) AS any_independent,
       min(f.detection_method) AS detection_method
FROM flood_events f
JOIN LATERAL (
    SELECT istat_code FROM comuni c
    WHERE ST_Intersects(c.geom, ST_PointOnSurface(f.geom)) ORDER BY istat_code LIMIT 1
) c ON true
LEFT JOIN LATERAL jsonb_array_elements(
    CASE WHEN jsonb_typeof(f.attributes -> 'made_from') = 'array'
         THEN f.attributes -> 'made_from' ELSE '[]'::jsonb END
) AS m(img) ON true
LEFT JOIN ems_verdetti v ON f.id LIKE v.mask_id || '-%'
GROUP BY coalesce(f.activation_code, f.id), c.istat_code
"""

_SQL_EFFIS = """
SELECT p.id AS chiave, p.area_ha, p.frp_hotspots
FROM fire_perimeters p
WHERE p.layer = 'nrt.ba.poly' AND p.fire_date IS NOT NULL
"""


def _made_from(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, str):
        value = json.loads(value)
    return [m for m in value or [] if isinstance(m, dict)]


async def leggi() -> dict[tuple[str, str], EoObservation]:
    """Le evidenze per ``(fonte, chiave)`` del catalogo, in una transazione di sola lettura."""
    async with acquire() as conn, conn.transaction(readonly=True):
        ems = await conn.fetch(_SQL_EMS)
        effis = await conn.fetch(_SQL_EFFIS)
    out: dict[tuple[str, str], EoObservation] = {}
    for r in ems:
        independent: bool | None = None
        if r["same_image"]:
            independent = False
        elif r["any_independent"]:
            independent = True
        out[("ems", r["chiave"])] = ems_observation(
            event_time=r["event_time"],
            observed_time=r["observed_time"],
            made_from=_made_from(r["made_from"]),
            verdict="to check" if r["to_check"] else None,
            independent=independent,
            detection_method=r["detection_method"],
        )
    for r in effis:
        out[("effis", r["chiave"])] = effis_observation(
            area_ha=r["area_ha"], firms_hotspots=r["frp_hotspots"]
        )
    return out


__all__ = ["leggi"]
