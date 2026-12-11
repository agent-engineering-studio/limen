"""Le righe della failure intelligence (#832). Sola lettura.

Tre letture, ognuna in una transazione ``readonly``:

* :func:`verified_events` — il registro delle verifiche con la misura
  congelata, che porta già il breakdown delle corse e del picco dello sweep:
  la diagnosi di un evento non dipende dalla retention;
* :func:`neighbour_peaks` — per un evento mancato, la previsione più alta
  nelle celle entro un raggio **fuori** dai suoi comuni, finché lo storico la
  tiene: è il segnale di un errore di localizzazione;
* :func:`alerts_without_event` — un comune-giorno per pericolo con almeno
  un'allerta spedita e nessun evento noto nel comune da un giorno prima a
  quattro dopo, con il breakdown della riga che l'ha prodotta.

Ogni filtro su ``risk_assessments`` porta ``computed_at``: è partizionata per
giorno.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any

from limen.core.event_corrections import RELOCATED_GEOGRAPHIC_ACCURACY
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import verifiche_eventi_repo as verifiche
from limen.data.repos.catalogo_verita_repo import landslide_overlay, overlaid
from limen.data.repos.verifiche_eventi_repo import NON_VERIFICABILE

#: Il tetto di ogni lettura: un job di misura, non la mappa.
ATTESA_S = 180.0


@dataclass(frozen=True, slots=True)
class EventRow:
    slug: str
    hazard: HazardType
    esito: str
    evento_at: datetime
    luogo: str
    comuni: tuple[str, ...]
    precisione_ora: str | None
    precisione_luogo: str | None
    misura: dict[str, Any]
    regione: str | None = None
    #: Il punto registrato (dalla notizia, o il centroide dei comuni).
    lon: float | None = None
    lat: float | None = None
    fonti: tuple[dict[str, Any], ...] = ()
    #: L'AOI del primo comune dell'evento: la regione su cui il laboratorio
    #: può rigiocarlo (#875). ``None`` se il comune non è in nessuna AOI.
    aoi_id: str | None = None
    #: Data o comuni corretti da ``event_corrections`` (#866): la misura
    #: congelata guardava un altro evento, e non si diagnostica.
    corrected: bool = False

    def stale(self, evento_at: datetime, comuni: tuple[str, ...]) -> EventRow:
        moved = comuni[:1] != self.comuni[:1]
        return replace(
            self,
            evento_at=evento_at,
            comuni=comuni,
            esito=NON_VERIFICABILE,
            misura={},
            corrected=True,
            # Il punto e l'AOI del comune corretto li mette `verified_events`.
            lon=None if moved else self.lon,
            lat=None if moved else self.lat,
            aoi_id=None if moved else self.aoi_id,
            # Testo libero della fonte: in un altro comune non dice più dove.
            regione=None if moved else self.regione,
        )


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


async def verified_events(*, dal: datetime | None, al: datetime | None) -> list[EventRow]:
    """Le verifiche della finestra ``[dal, al)`` attraverso ``event_corrections``.

    Un doppione esce; una verifica con data o comuni corretti è
    ``non_verificabile`` con ``corrected``, senza misura, nella finestra della
    data corretta e sul punto del comune corretto. Senza correzioni sono le
    righe del registro, tali e quali."""
    corrections = await verifiche.load_corrections()
    if not corrections:
        return await _verified_events(dal=dal, al=al)
    rows = await _verified_events(dal=None, al=None)

    def _inside(r: EventRow) -> bool:
        return (dal is None or r.evento_at >= dal) and (al is None or r.evento_at < al)

    overlays = await verifiche.overlays_for(rows, corrections)
    if not overlays:
        return [r for r in rows if _inside(r)]
    out = [r for r in verifiche.corrected(rows, overlays) if _inside(r)]
    before = {r.slug: r.comuni[:1] for r in rows}
    moves = {r.slug: r.comuni[0] for r in out if r.comuni[:1] != before[r.slug] and r.comuni}
    points = await verifiche.relocate(moves)
    # Spostata di comune: il punto è la cella del comune nuovo, e se ne sa il
    # comune, non il punto (#884).
    out = [
        replace(
            r,
            lon=p.lon,
            lat=p.lat,
            aoi_id=p.aoi_id,
            precisione_luogo=RELOCATED_GEOGRAPHIC_ACCURACY,
        )
        if (p := points.get(r.slug))
        else r
        for r in out
    ]
    # L'ordine della query: pericolo (l'ordine dell'enum SQL), data, slug.
    rank = {h: i for i, h in enumerate(dict.fromkeys(r.hazard for r in rows))}
    return sorted(out, key=lambda r: (rank[r.hazard], r.evento_at, r.slug))


async def _verified_events(*, dal: datetime | None, al: datetime | None) -> list[EventRow]:
    async with acquire() as conn, conn.transaction(readonly=True):
        rows = await conn.fetch(
            """
            SELECT slug, hazard_type::text AS hazard, esito, evento_at, luogo, comuni,
                   precisione_ora, precisione_luogo, misura, regione, fonti,
                   ST_X(geom) AS lon, ST_Y(geom) AS lat,
                   (SELECT c.aoi_id FROM comuni c
                    WHERE c.istat_code = ANY (verifiche_eventi.comuni)
                    ORDER BY array_position(verifiche_eventi.comuni, c.istat_code)
                    LIMIT 1) AS aoi_id
            FROM verifiche_eventi
            WHERE ($1::timestamptz IS NULL OR evento_at >= $1)
              AND ($2::timestamptz IS NULL OR evento_at < $2)
            ORDER BY hazard_type, evento_at, slug
            """,
            dal,
            al,
            timeout=ATTESA_S,
        )
    return [
        EventRow(
            slug=r["slug"],
            hazard=HazardType(r["hazard"]),
            esito=r["esito"],
            evento_at=r["evento_at"],
            luogo=r["luogo"],
            comuni=tuple(r["comuni"]),
            precisione_ora=r["precisione_ora"],
            precisione_luogo=r["precisione_luogo"],
            misura=_json(r["misura"]) or {},
            regione=r["regione"],
            lon=r["lon"],
            lat=r["lat"],
            fonti=tuple(_json(r["fonti"]) or ()),
            aoi_id=r["aoi_id"],
        )
        for r in rows
    ]


@dataclass(frozen=True, slots=True)
class NeighbourPeak:
    cell: str
    cls: str
    score: float
    distance_km: float
    run_at: datetime
    horizon_h: int


_SQL_VICINI = """
WITH ev AS (
    SELECT v.geom, v.evento_at AS t, make_interval(hours => $3::int) AS tol, v.comuni,
           v.hazard_type
    FROM verifiche_eventi v WHERE v.slug = $1 AND v.geom IS NOT NULL
),
vicine AS (
    SELECT g.id, ST_Distance(ST_Transform(g.centroid, 3035), ST_Transform(ev.geom, 3035)) AS d
    FROM grid_cells g, ev
    WHERE g.centroid && ST_Expand(ev.geom, $2::float8 / 70000.0)
      AND ST_DWithin(ST_Transform(g.centroid, 3035), ST_Transform(ev.geom, 3035), $2::float8)
      AND g.id NOT IN (SELECT cell_id FROM cell_comune_tutte cc, ev
                       WHERE cc.istat_code = ANY (ev.comuni))
),
ordine(class, rango) AS (
    VALUES ('None', 0), ('Low', 1), ('Moderate', 2), ('High', 3), ('VeryHigh', 4)
)
SELECT ra.cell_id, ra.class, ra.score, vicine.d, ra.computed_at,
       ltrim(rtrim(ra.horizon, 'h'), '+')::int AS horizon_h
FROM risk_assessments ra
JOIN vicine ON vicine.id = ra.cell_id
JOIN ordine o ON o.class = ra.class, ev
WHERE ra.hazard_type = ev.hazard_type
  AND ra.horizon LIKE '+%'
  AND ra.measured IS NOT FALSE
  AND ra.computed_at BETWEEN ev.t - interval '80 hours' - ev.tol AND ev.t - interval '6 hours'
  AND ra.computed_at + make_interval(hours => ltrim(rtrim(ra.horizon, 'h'), '+')::int)
      BETWEEN ev.t - ev.tol AND ev.t + ev.tol
ORDER BY o.rango DESC, ra.score DESC
LIMIT 1
"""


async def neighbour_peaks(
    slugs: list[str], *, radius_km: float, tolerance_h: int
) -> dict[str, NeighbourPeak]:
    """La previsione più alta, almeno 6 h prima, nelle celle vicine fuori dai
    comuni dell'evento. Un evento senza punto, o fuori dallo storico, non ha
    riga: ``{}`` per lui, non una classe inventata."""
    out: dict[str, NeighbourPeak] = {}
    async with acquire() as conn, conn.transaction(readonly=True):
        for slug in slugs:
            r = await conn.fetchrow(
                _SQL_VICINI, slug, radius_km * 1000.0, tolerance_h, timeout=ATTESA_S
            )
            if r is not None:
                out[slug] = NeighbourPeak(
                    cell=r["cell_id"],
                    cls=r["class"],
                    score=float(r["score"]),
                    distance_km=float(r["d"]) / 1000.0,
                    run_at=r["computed_at"],
                    horizon_h=int(r["horizon_h"]),
                )
    return out


@dataclass(frozen=True, slots=True)
class AlertRow:
    hazard: HazardType
    istat: str
    comune: str | None
    day: date
    cell: str | None
    dispatched_at: datetime
    score: float
    level: str
    factors: dict[str, Any] | None
    factors_at: datetime | None
    #: Il punteggio della riga del breakdown, che può differire da ``score``.
    factors_score: float | None
    #: Il punto interno del comune: l'allerta è per comune-giorno, non per punto.
    lon: float | None = None
    lat: float | None = None
    aoi_id: str | None = None


_SQL_ALLERTE = """
WITH a AS (
    -- Una spedizione per cella ha il comune da `cell_comune_tutte`; una per
    -- comune (`ALERT__LEVEL=comune`, #884) lo porta già e non ha cella.
    SELECT DISTINCT ON (ad.hazard_type, COALESCE(ad.istat_code, cc.istat_code),
                        (ad.dispatched_at AT TIME ZONE 'UTC')::date)
           ad.hazard_type, COALESCE(ad.istat_code, cc.istat_code) AS istat_code,
           (ad.dispatched_at AT TIME ZONE 'UTC')::date AS giorno,
           ad.cell_id, ad.dispatched_at, ad.score, ad.level
    FROM alert_dispatches ad
    LEFT JOIN cell_comune_tutte cc ON cc.cell_id = ad.cell_id AND ad.istat_code IS NULL
    WHERE ad.dispatched_at >= $1 AND ad.dispatched_at < $2
      AND COALESCE(ad.istat_code, cc.istat_code) IS NOT NULL
    ORDER BY ad.hazard_type, COALESCE(ad.istat_code, cc.istat_code),
             (ad.dispatched_at AT TIME ZONE 'UTC')::date,
             ad.score DESC, ad.dispatched_at
),
-- Gli eventi noti nella finestra allargata, collocati nel comune: la cronaca
-- col suo elenco, le frane per punto, gli allagamenti EMS e i perimetri
-- EFFIS per un punto interno (le stesse regole del catalogo, #825).
veri AS (
    SELECT v.hazard_type, u.istat, v.evento_at AS t
    FROM verifiche_eventi v CROSS JOIN LATERAL unnest(v.comuni) AS u(istat)
    WHERE v.evento_at BETWEEN $1 - interval '4 days' AND $2 + interval '1 day'
    UNION ALL
    SELECT 'landslide'::hazard_type, c.istat_code, l.event_time
    FROM landslide_events l JOIN comuni c ON ST_Intersects(c.geom, l.geom)
    WHERE l.event_time BETWEEN $1 - interval '4 days' AND $2 + interval '1 day'
    UNION ALL
    SELECT 'flood'::hazard_type, c.istat_code, f.event_time
    FROM flood_events f JOIN comuni c ON ST_Intersects(c.geom, ST_PointOnSurface(f.geom))
    WHERE f.event_time BETWEEN $1 - interval '4 days' AND $2 + interval '1 day'
    UNION ALL
    SELECT 'wildfire'::hazard_type, c.istat_code,
           (p.fire_date::timestamp + interval '12 hours') AT TIME ZONE 'UTC'
    FROM fire_perimeters p JOIN comuni c ON ST_Intersects(c.geom, ST_PointOnSurface(p.geom))
    WHERE p.layer = 'nrt.ba.poly'
      AND p.fire_date BETWEEN ($1 - interval '4 days')::date AND ($2 + interval '1 day')::date
)
SELECT a.hazard_type::text AS hazard, a.istat_code, cm.name AS comune, a.giorno, a.cell_id,
       a.dispatched_at, a.score, a.level, r.factors, r.computed_at,
       r.score AS factors_score, ST_X(cm.centroid) AS lon, ST_Y(cm.centroid) AS lat,
       cm.aoi_id
FROM a
LEFT JOIN comuni cm ON cm.istat_code = a.istat_code
LEFT JOIN LATERAL (
    SELECT ra.factors, ra.computed_at, ra.score FROM risk_assessments ra
    WHERE ra.cell_id = a.cell_id AND ra.hazard_type = a.hazard_type AND ra.horizon = '24h'
      AND ra.computed_at BETWEEN a.dispatched_at - interval '3 days'
                             AND a.dispatched_at + interval '10 minutes'
    ORDER BY ra.computed_at DESC LIMIT 1
) r ON true
WHERE NOT EXISTS (
    SELECT 1 FROM veri
    WHERE veri.hazard_type = a.hazard_type AND veri.istat = a.istat_code
      AND veri.t BETWEEN a.giorno - interval '1 day' AND a.giorno + interval '4 days'
)
ORDER BY a.hazard_type, a.giorno, a.istat_code
"""


async def alerts_without_event(*, dal: datetime, al: datetime) -> list[AlertRow]:
    """Un comune-giorno per pericolo con un'allerta e nessun evento noto.

    «Nessun evento noto» non è «nessun evento»: le fonti del 2026 sono la
    cronaca e i perimetri EFFIS, e un'allerta senza evento qui è un candidato
    falso allarme, non un falso allarme provato. Il breakdown è quello della
    riga dello sweep scritta per ultima prima dell'allerta (scrittura sparsa,
    #135): con la classe invariata può essere di qualche ora prima.
    """
    # Le frane delle fonti e le verifiche attraverso `event_corrections`
    # (doppioni, date, comuni): un evento noto spostato altrove non copre più
    # il comune vecchio, e copre quello corretto.
    sql, extra = overlaid(_SQL_ALLERTE, await landslide_overlay(), 3)
    sql, extra_v = verifiche.overlaid_verifications(
        sql, await verifiche.verification_substitutes(), 3 + len(extra)
    )
    async with acquire() as conn, conn.transaction(readonly=True):
        rows = await conn.fetch(sql, dal, al, *extra, *extra_v, timeout=ATTESA_S)
    return [
        AlertRow(
            hazard=HazardType(r["hazard"]),
            istat=r["istat_code"],
            comune=r["comune"],
            day=r["giorno"],
            cell=r["cell_id"],
            dispatched_at=r["dispatched_at"],
            score=float(r["score"]),
            level=r["level"],
            factors=_json(r["factors"]),
            factors_at=r["computed_at"],
            factors_score=None if r["factors_score"] is None else float(r["factors_score"]),
            lon=r["lon"],
            lat=r["lat"],
            aoi_id=r["aoi_id"],
        )
        for r in rows
    ]


__all__ = [
    "AlertRow",
    "EventRow",
    "NeighbourPeak",
    "alerts_without_event",
    "neighbour_peaks",
    "verified_events",
]
