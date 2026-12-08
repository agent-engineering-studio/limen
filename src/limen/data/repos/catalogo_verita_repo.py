"""Le segnalazioni degli eventi veri, collocate nel loro comune (#825). Sola lettura.

Ogni fonte ha la sua tabella e la sua geometria: un punto per le frane, un
poligono per le aree allagate (EMS) e bruciate (catasti, EFFIS), un elenco di comuni
per la cronaca. Qui diventano tutte una riga per comune, con il codice ISTAT
e la regione presi dalla geometria del comune, mai dal nome scritto nella
fonte (che oggi è in 28 grafie, «Lombardy» e «Lombardia» comprese).

Le frane della cronaca stanno sia in ``verifiche_eventi`` sia in
``landslide_events`` (``source = 'stampa'``): si leggono solo dalla seconda.

Di EFFIS si legge solo lo strato ``nrt.ba.poly``: ``ms:modis.ba.poly`` mappa gli
stessi incendi da un sensore più grossolano, e li conterebbe due volte con una
data diversa.
"""

from __future__ import annotations

from dataclasses import dataclass

import asyncpg

from limen.core.catalogo_verita import Segnalazione
from limen.core.event_corrections import Correction
from limen.core.models.hazard import HazardType
from limen.data.db import acquire

_SQL = """
WITH frane AS (
    SELECT 'landslide' AS hazard, l.source AS fonte, l.id AS chiave, l.event_time AS quando,
           c.istat_code, c.aoi_id, l.temporal_accuracy AS p_ora,
           l.geographic_accuracy AS p_luogo, 1 AS outlets, false AS authority
    FROM landslide_events l
    JOIN LATERAL (
        SELECT istat_code, aoi_id FROM comuni c
        WHERE ST_Intersects(c.geom, l.geom) ORDER BY istat_code LIMIT 1
    ) c ON true
),
allagamenti AS (
    SELECT 'flood' AS hazard, 'ems' AS fonte,
           coalesce(f.activation_code, f.id) || ':' || c.istat_code AS chiave,
           min(f.event_time) AS quando, c.istat_code, c.aoi_id,
           'T3' AS p_ora, 'P1' AS p_luogo, 1 AS outlets, false AS authority
    FROM flood_events f
    JOIN LATERAL (
        SELECT istat_code, aoi_id FROM comuni c
        WHERE ST_Intersects(c.geom, ST_PointOnSurface(f.geom)) ORDER BY istat_code LIMIT 1
    ) c ON true
    GROUP BY coalesce(f.activation_code, f.id), c.istat_code, c.aoi_id
),
incendi AS (
    SELECT 'wildfire' AS hazard, 'catasti' AS fonte, i.id AS chiave,
           (i.fire_date::timestamp + interval '12 hours') AT TIME ZONE 'UTC' AS quando,
           c.istat_code, c.aoi_id, 'T3' AS p_ora, 'P1' AS p_luogo, 1 AS outlets,
           false AS authority
    FROM catasti_incendi i
    JOIN LATERAL (
        SELECT istat_code, aoi_id FROM comuni c
        WHERE ST_Intersects(c.geom, ST_PointOnSurface(i.geom)) ORDER BY istat_code LIMIT 1
    ) c ON true
),
effis AS (
    SELECT 'wildfire' AS hazard, 'effis' AS fonte, p.id AS chiave,
           (p.fire_date::timestamp + interval '12 hours') AT TIME ZONE 'UTC' AS quando,
           c.istat_code, c.aoi_id, 'T3' AS p_ora, 'P1' AS p_luogo, 1 AS outlets,
           false AS authority
    FROM fire_perimeters p
    JOIN LATERAL (
        SELECT istat_code, aoi_id FROM comuni c
        WHERE ST_Intersects(c.geom, ST_PointOnSurface(p.geom)) ORDER BY istat_code LIMIT 1
    ) c ON true
    WHERE p.layer = 'nrt.ba.poly' AND p.fire_date IS NOT NULL
),
cronaca AS (
    SELECT v.hazard_type::text AS hazard, 'cronaca' AS fonte,
           v.slug || ':' || c.istat_code AS chiave,
           v.evento_at AS quando, c.istat_code, c.aoi_id,
           v.precisione_ora AS p_ora, v.precisione_luogo AS p_luogo,
           greatest(1, (
               SELECT count(DISTINCT lower(coalesce(f->>'testata', f->>'ente', f->>'url')))
               FROM jsonb_array_elements(v.fonti) f
           ))::int AS outlets,
           EXISTS (SELECT 1 FROM jsonb_array_elements(v.fonti) f WHERE f ? 'ente') AS authority
    FROM verifiche_eventi v
    CROSS JOIN LATERAL unnest(v.comuni) AS u(istat)
    JOIN comuni c ON c.istat_code = u.istat
    WHERE v.hazard_type <> 'landslide'
)
SELECT * FROM frane
UNION ALL SELECT * FROM allagamenti
UNION ALL SELECT * FROM incendi
UNION ALL SELECT * FROM effis
UNION ALL SELECT * FROM cronaca
"""

_SQL_FUORI = """
SELECT 'landslide:' || source AS fonte, count(*) AS righe FROM landslide_events l
WHERE NOT EXISTS (SELECT 1 FROM comuni c WHERE ST_Intersects(c.geom, l.geom))
GROUP BY source
UNION ALL
SELECT 'flood:ems', count(*) FROM flood_events f
WHERE NOT EXISTS (SELECT 1 FROM comuni c WHERE ST_Intersects(c.geom, ST_PointOnSurface(f.geom)))
UNION ALL
SELECT 'wildfire:catasti', count(*) FROM catasti_incendi i
WHERE NOT EXISTS (SELECT 1 FROM comuni c WHERE ST_Intersects(c.geom, ST_PointOnSurface(i.geom)))
UNION ALL
SELECT 'wildfire:effis', count(*) FROM fire_perimeters p
WHERE p.layer = 'nrt.ba.poly' AND p.fire_date IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM comuni c WHERE ST_Intersects(c.geom, ST_PointOnSurface(p.geom)))
"""


@dataclass(frozen=True, slots=True)
class Lettura:
    segnalazioni: list[Segnalazione]
    #: Righe di ogni fonte che non cadono in nessun comune (mare, estero).
    fuori_dai_comuni: dict[str, int]
    #: Le correzioni del catalogo (#884), in ordine di registro: chi costruisce
    #: il catalogo le passa a ``build_catalogue``.
    corrections: tuple[Correction, ...] = ()
    #: Righe del registro che non si leggono (campo o valore fuori schema):
    #: saltate, non rompono la misura.
    invalid_corrections: tuple[int, ...] = ()


async def segnalazioni(conn: asyncpg.Connection) -> list[Segnalazione]:
    """Le segnalazioni, sulla connessione (e nella transazione) di chi chiama."""
    righe = await conn.fetch(_SQL)
    return [
        Segnalazione(
            hazard=HazardType(r["hazard"]),
            fonte=r["fonte"],
            chiave=r["chiave"],
            quando=r["quando"],
            istat=r["istat_code"],
            regione=r["aoi_id"],
            precisione_ora=r["p_ora"],
            precisione_luogo=r["p_luogo"],
            outlets=r["outlets"],
            authority=r["authority"],
        )
        for r in righe
    ]


async def leggi() -> Lettura:
    """Tutte le segnalazioni e le correzioni, in una transazione di sola lettura."""
    from limen.data.repos import event_corrections_repo

    async with acquire() as conn, conn.transaction(readonly=True):
        lette = await segnalazioni(conn)
        fuori = await conn.fetch(_SQL_FUORI)
        corrections, invalid = await event_corrections_repo.load(conn)
    return Lettura(
        segnalazioni=lette,
        fuori_dai_comuni={r["fonte"]: r["righe"] for r in fuori if r["righe"]},
        corrections=tuple(corrections),
        invalid_corrections=tuple(invalid),
    )


__all__ = ["Lettura", "leggi", "segnalazioni"]
