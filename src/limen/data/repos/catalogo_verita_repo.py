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

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

import asyncpg

from limen.core.catalogo_verita import Segnalazione, configurazione
from limen.core.event_corrections import (
    POLYGON_SOURCES,
    RELOCATED_GEOGRAPHIC_ACCURACY,
    CellPlace,
    Correction,
    ReportOverlay,
    corrections_digest,
    polygon_date_moves,
    report_id,
    report_overlays,
    shifted_polygons,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.db import acquire

log = get_logger(__name__)

_SQL_FRANE = """
    SELECT 'landslide' AS hazard, l.source AS fonte, l.id AS chiave, l.event_time AS quando,
           c.istat_code, c.aoi_id, l.temporal_accuracy AS p_ora,
           l.geographic_accuracy AS p_luogo, 1 AS outlets, false AS authority
    FROM landslide_events l
    JOIN LATERAL (
        SELECT istat_code, aoi_id FROM comuni c
        WHERE ST_Intersects(c.geom, l.geom) ORDER BY istat_code LIMIT 1
    ) c ON true
"""

_SQL = f"""
WITH frane AS ({_SQL_FRANE}),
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


def _reports(righe: list[asyncpg.Record]) -> list[Segnalazione]:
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


async def segnalazioni(conn: asyncpg.Connection) -> list[Segnalazione]:
    """Le segnalazioni, sulla connessione (e nella transazione) di chi chiama."""
    return _reports(await conn.fetch(_SQL))


@dataclass(frozen=True, slots=True)
class LandslideOverlay:
    """Le correzioni del catalogo sulle righe di ``landslide_events``, per id.

    ``overlays``: le righe il cui evento ha una correzione di data, comune o
    doppione; ``relocated``: per ogni evento col comune corretto, la cella del
    comune nuovo più vicina al punto della fonte (assente se il comune nuovo
    non ha celle). Vuoto: nessuna correzione, le righe valgono com'erano."""

    overlays: dict[str, ReportOverlay] = field(default_factory=dict)
    relocated: dict[str, CellPlace] = field(default_factory=dict)
    #: SHA-256 delle correzioni sulle frane in vigore, per la provenienza.
    digest: str | None = None

    @property
    def touched(self) -> list[str]:
        """Gli id delle righe toccate: chi filtra in SQL per finestra o AOI
        le legge comunque, perché una correzione può portarle dentro."""
        return sorted(self.overlays)


#: ``landslide_events`` con le correzioni, al posto della tabella in una query
#: di misura: le righe toccate escono dalla lettura grezza e rientrano, se non
#: sono doppioni né spostate in un comune senza celle, con la data corretta e,
#: per un comune corretto, sul centroide della cella di ``relocated`` (la
#: stessa cella di ``overlay_event_cells``) con la precisione del comune
#: (``RELOCATED_GEOGRAPHIC_ACCURACY``): il punto della fonte stava in un altro
#: comune. ``{p}`` è il primo parametro libero.
_SQL_OVERLAID = """(
    SELECT e.id, e.source, e.event_time, e.temporal_accuracy, e.geographic_accuracy, e.geom
    FROM landslide_events e WHERE NOT (e.id = ANY(${p0}::text[]))
    UNION ALL
    SELECT e.id, e.source, coalesce(u.event_time, e.event_time), e.temporal_accuracy,
           CASE WHEN u.lon IS NULL THEN e.geographic_accuracy ELSE '{relocated}' END,
           coalesce(ST_SetSRID(ST_MakePoint(u.lon, u.lat), 4326), e.geom)
    FROM unnest(${p1}::text[], ${p2}::timestamptz[], ${p3}::float8[], ${p4}::float8[])
         AS u(id, event_time, lon, lat)
    JOIN landslide_events e ON e.id = u.id
)"""

_TABLE = re.compile(r"\blandslide_events(?=\s+[a-z_]+\b)")


@dataclass(frozen=True, slots=True)
class Substitutes:
    """Le righe di ``landslide_events`` riscritte dalle correzioni.

    ``excluded``: tutte le righe toccate, tolte dalla lettura grezza; le altre
    liste, allineate, sono quelle che rientrano: id, data corretta (``None``
    = quella della fonte) e punto (``None`` = la geometria della fonte)."""

    excluded: list[str]
    ids: list[str]
    times: list[datetime | None]
    lons: list[float | None]
    lats: list[float | None]


def substitutes(overlay: LandslideOverlay) -> Substitutes:
    """Pure: le stesse regole di ``overlay_event_cells``, per id di riga.

    Un doppione esce; un comune corretto porta l'evento sul centroide della
    cella del comune nuovo, o lo toglie se il comune non ha celle; una data
    corretta sostituisce quella della fonte."""
    out = Substitutes([], [], [], [], [])
    for event_id in overlay.touched:
        ov = overlay.overlays[event_id]
        out.excluded.append(event_id)
        if ov.merged:
            continue
        lon: float | None = None
        lat: float | None = None
        if ov.istat is not None:
            place = overlay.relocated.get(event_id)
            if place is None or place.lon is None or place.lat is None:
                continue
            lon, lat = place.lon, place.lat
        out.ids.append(event_id)
        out.times.append(ov.occurred_at)
        out.lons.append(lon)
        out.lats.append(lat)
    return out


def overlaid(
    sql: str, overlay: LandslideOverlay | None, first_param: int
) -> tuple[str, list[object]]:
    """``sql`` che legge ``landslide_events`` attraverso le correzioni, e i
    parametri da aggiungere in coda (da ``$first_param``).

    Ogni ``landslide_events <alias>`` diventa la sottoquery corretta. Senza
    correzioni la query e gli argomenti sono quelli di prima, tali e quali."""
    if overlay is None or not overlay.overlays:
        return sql, []
    sub = _SQL_OVERLAID.format(
        relocated=RELOCATED_GEOGRAPHIC_ACCURACY,
        **{f"p{i}": first_param + i for i in range(5)},
    )
    s = substitutes(overlay)
    return _TABLE.sub(lambda _m: sub, sql), [s.excluded, s.ids, s.times, s.lons, s.lats]


_SQL_RELOCATE = """
SELECT u.id, g.id AS cell_id, g.aoi_id,
       ST_X(ST_Centroid(g.geom)) AS lon, ST_Y(ST_Centroid(g.geom)) AS lat
FROM unnest($1::text[], $2::text[]) AS u(id, istat)
JOIN landslide_events e ON e.id = u.id
JOIN comuni c ON c.istat_code = u.istat
CROSS JOIN LATERAL (
    SELECT g.id, g.aoi_id, g.geom FROM grid_cells g
    WHERE ST_Intersects(g.geom, c.geom)
    ORDER BY g.geom <-> e.geom, g.id LIMIT 1
) g
"""


def staying_put(
    reports: Sequence[Segnalazione], by_report: Mapping[str, ReportOverlay]
) -> dict[str, ReportOverlay]:
    """Pure: per chiave di riga, l'effetto delle correzioni; una riga del gruppo
    che sta già nel comune corretto non si sposta, e tiene punto e precisione."""
    out: dict[str, ReportOverlay] = {}
    for r in reports:
        ov = by_report.get(report_id(r))
        if ov is None:
            continue
        if ov.istat is not None and ov.istat == r.istat:
            ov = replace(ov, istat=None, region=None)
            if ov == ReportOverlay():
                continue
        out[r.chiave] = ov
    return out


async def landslide_overlay() -> LandslideOverlay:
    """Le correzioni sulle frane delle fonti, in una transazione di sola lettura.

    Senza correzioni di data, comune o doppione sulle frane torna vuoto senza
    leggere le segnalazioni."""
    from limen.data.repos import event_corrections_repo

    async with acquire() as conn, conn.transaction(readonly=True):
        corrections, invalid = await event_corrections_repo.load(conn)
        if invalid:
            log.warning("catalogo_verita.corrections_invalid", ids=invalid)
        mine = [
            c for c in corrections if c.hazard is HazardType.LANDSLIDE and c.field != "independent"
        ]
        if not mine:
            return LandslideOverlay()
        reports = _reports(await conn.fetch(_SQL_FRANE))
        by_report = report_overlays(reports, configurazione(), mine, HazardType.LANDSLIDE)
        overlays = staying_put(reports, by_report)
        moves = {k: ov.istat for k, ov in overlays.items() if ov.istat is not None}
        relocated: dict[str, CellPlace] = {}
        if moves:
            ids = sorted(moves)
            for r in await conn.fetch(_SQL_RELOCATE, ids, [moves[i] for i in ids]):
                relocated[r["id"]] = CellPlace(
                    cell_id=str(r["cell_id"]),
                    aoi_id=str(r["aoi_id"]),
                    lon=float(r["lon"]),
                    lat=float(r["lat"]),
                )
    return LandslideOverlay(overlays, relocated, corrections_digest(mine))


@dataclass(frozen=True, slots=True)
class PolygonOverlay:
    """Le date corrette dei poligoni di verità di un backtest per cella.

    ``times``: per id del poligono (``flood_events.id``, ``catasti_incendi.id``)
    il momento corretto dell'evento; vuoto: nessuna correzione di data li
    tocca, le righe valgono com'erano. Le regole in
    :func:`~limen.core.event_corrections.polygon_date_moves`."""

    hazard: HazardType
    times: dict[str, datetime] = field(default_factory=dict)
    #: SHA-256 delle correzioni del pericolo in vigore, per la provenienza.
    digest: str | None = None

    def describe(self) -> str:
        """Le correzioni applicate alla verità, per la provenienza del report."""
        return (
            f"{len(self.times)} poligoni con la data corretta da event_corrections"
            f" (impronta {(self.digest or '')[:12]})"
        )


_SQL_EMS_POLYGONS = """
SELECT f.id, coalesce(f.activation_code, f.id) || ':' || c.istat_code AS chiave, f.event_time
FROM flood_events f
JOIN LATERAL (
    SELECT istat_code FROM comuni c
    WHERE ST_Intersects(c.geom, ST_PointOnSurface(f.geom)) ORDER BY istat_code LIMIT 1
) c ON true
WHERE coalesce(f.activation_code, f.id) = ANY($1::text[])
"""


async def polygon_overlay(hazard: HazardType) -> PolygonOverlay:
    """Le correzioni di data sui poligoni di ``hazard`` (alluvione: EMS; incendio:
    catasti regionali), in una transazione di sola lettura.

    Senza correzioni di data del pericolo torna vuoto senza leggere le
    segnalazioni: la verità del backtest è quella di prima, tale e quale."""
    from limen.data.repos import event_corrections_repo

    source = POLYGON_SOURCES.get(hazard)
    if source is None:
        return PolygonOverlay(hazard)
    async with acquire() as conn, conn.transaction(readonly=True):
        corrections, invalid = await event_corrections_repo.load(conn)
        if invalid:
            log.warning("catalogo_verita.corrections_invalid", ids=invalid)
        mine = [c for c in corrections if c.hazard is hazard and c.field != "independent"]
        if not any(c.field == "occurred_at" for c in mine):
            return PolygonOverlay(hazard)
        reports = _reports(
            await conn.fetch(f"SELECT * FROM ({_SQL}) s WHERE s.hazard = $1", hazard.value)
        )
        moves = polygon_date_moves(reports, configurazione(), mine, hazard)
        if not moves:
            return PolygonOverlay(hazard, digest=corrections_digest(mine))
        prefix = f"{source}:"
        if hazard is HazardType.FLOOD:
            activations = sorted({k[len(prefix) :].rsplit(":", 1)[0] for k in moves})
            rows = [
                (str(r["id"]), prefix + str(r["chiave"]), r["event_time"])
                for r in await conn.fetch(_SQL_EMS_POLYGONS, activations)
            ]
        else:
            rows = [
                (r.chiave, report_id(r), r.quando)
                for r in reports
                if r.fonte == source and report_id(r) in moves
            ]
    return PolygonOverlay(hazard, shifted_polygons(rows, moves), corrections_digest(mine))


#: ``flood_events <alias>`` con le date corrette, al posto della tabella in una
#: query di verità: solo le colonne che servono a dire dove e quando.
_SQL_FLOODS_OVERLAID = """(
    SELECT f.id, f.activation_code, coalesce(u.event_time, f.event_time) AS event_time, f.geom
    FROM flood_events f
    LEFT JOIN unnest(${p0}::text[], ${p1}::timestamptz[]) AS u(id, event_time) ON u.id = f.id
)"""

_FLOOD_TABLE = re.compile(r"\bflood_events(?=\s+[a-z_]+\b)")


def overlaid_floods(
    sql: str, overlay: PolygonOverlay | None, first_param: int
) -> tuple[str, list[object]]:
    """``sql`` che legge ``flood_events`` con le date corrette, e i parametri da
    aggiungere in coda (da ``$first_param``). Senza correzioni la query e gli
    argomenti sono quelli di prima, tali e quali."""
    if overlay is None or not overlay.times:
        return sql, []
    sub = _SQL_FLOODS_OVERLAID.format(p0=first_param, p1=first_param + 1)
    ids = sorted(overlay.times)
    out, n = _FLOOD_TABLE.subn(lambda _m: sub, sql)
    if n == 0:
        # Una query senza alias resterebbe grezza in silenzio: è un errore di codice.
        raise ValueError("flood_events senza alias: la query non passa dalle correzioni")
    return out, [ids, [overlay.times[i] for i in ids]]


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


__all__ = [
    "LandslideOverlay",
    "Lettura",
    "PolygonOverlay",
    "Substitutes",
    "landslide_overlay",
    "leggi",
    "overlaid",
    "overlaid_floods",
    "polygon_overlay",
    "segnalazioni",
    "staying_put",
    "substitutes",
]
