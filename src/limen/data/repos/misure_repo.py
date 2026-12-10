"""Le righe per le misure offline (#480): feature per cella e verità, in sola lettura.

* **Incendio**: positiva la cella coperta per almeno ``copertura`` da perimetri
  EFFIS con ``fire_date`` nel periodo; dominio, ogni cella con la feature.
* **Alluvione**: positiva la cella coperta per almeno ``copertura`` da aree
  allagate Copernicus EMS con ``event_time`` nel periodo; dominio, le sole
  celle dentro una maschera di osservazione dello stesso periodo — fuori dalle
  maschere nessuno ha guardato, e «non osservata» non è «asciutta».

Le aree in EPSG:3035. Più perimetri sovrapposti possono contare due volte la
stessa superficie: la quota si tronca a 1, e la soglia guarda solo se la
supera.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos.catalogo_verita_repo import LandslideOverlay, overlaid

#: Le misure su 312.000 celle escono dal timeout di default del pool.
_TIMEOUT_S = 1800.0

_VERITA = {
    HazardType.WILDFIRE: """
        COALESCE((
            SELECT sum(ST_Area(ST_Transform(ST_Intersection(g.geom, p.geom), 3035)))
              FROM v_fire_perimeters p
             WHERE p.geom && g.geom AND ST_Intersects(p.geom, g.geom)
               AND p.fire_date BETWEEN $1 AND $2
        ), 0)
    """,
    HazardType.FLOOD: """
        COALESCE((
            SELECT sum(ST_Area(ST_Transform(ST_Intersection(g.geom, e.geom), 3035)))
              FROM flood_events e
             WHERE e.geom && g.geom AND ST_Intersects(e.geom, g.geom)
               AND e.event_time::date BETWEEN $1 AND $2
        ), 0)
    """,
}

_DOMINIO = {
    HazardType.WILDFIRE: "TRUE",
    HazardType.FLOOD: """
        EXISTS (
            SELECT 1 FROM flood_observation_masks m
             WHERE m.geom && g.geom AND ST_Intersects(m.geom, g.centroid)
               AND m.observed_time::date BETWEEN $1 AND $2
        )
    """,
}


@dataclass(frozen=True, slots=True)
class CellaMisura:
    lon: float
    lat: float
    quota: float | None
    valore: float
    positiva: bool


async def colonne_numeriche() -> list[str]:
    """Le colonne numeriche di ``cell_static_factors``: le sole feature ammesse."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT column_name FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'cell_static_factors'
               AND data_type IN ('double precision', 'integer', 'numeric', 'real', 'bigint')
             ORDER BY column_name
            """
        )
    return [str(r["column_name"]) for r in rows]


async def celle(
    hazard: HazardType, feature: str, *, dal: date, al: date, copertura: float
) -> list[CellaMisura]:
    """Una riga per cella del dominio: centroide, quota, valore, positiva."""
    if hazard not in _VERITA:
        raise ValueError(f"nessuna verità per {hazard.value}")
    if feature not in await colonne_numeriche():
        raise ValueError(f"{feature!r} non è una colonna numerica di cell_static_factors")
    # `feature` è nel elenco delle colonne vere dello schema: l'interpolazione
    # non porta testo dall'esterno.
    sql = f"""
        SELECT ST_X(g.centroid) AS lon, ST_Y(g.centroid) AS lat, f.elevation_m AS quota,
               f.{feature}::float8 AS valore,
               LEAST(1.0, {_VERITA[hazard]} / ST_Area(ST_Transform(g.geom, 3035))) AS quota_coperta
          FROM grid_cells g
          JOIN cell_static_factors f ON f.cell_id = g.id
         WHERE f.{feature} IS NOT NULL AND {_DOMINIO[hazard]}
    """
    async with acquire() as conn:
        rows = await conn.fetch(sql, dal, al, timeout=_TIMEOUT_S)
    return [
        CellaMisura(
            lon=float(r["lon"]),
            lat=float(r["lat"]),
            quota=None if r["quota"] is None else float(r["quota"]),
            valore=float(r["valore"]),
            positiva=float(r["quota_coperta"]) >= copertura,
        )
        for r in rows
    ]


@dataclass(frozen=True, slots=True)
class Luogo:
    lon: float
    lat: float
    quota: float | None


async def luoghi(aoi_id: str) -> dict[str, Luogo]:
    """Centroide e quota di ogni cella di ``aoi_id``, per gli strati della misura."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT g.id, ST_X(g.centroid) AS lon, ST_Y(g.centroid) AS lat, f.elevation_m AS quota
              FROM grid_cells g LEFT JOIN cell_static_factors f ON f.cell_id = g.id
             WHERE g.aoi_id = $1
            """,
            aoi_id,
            timeout=_TIMEOUT_S,
        )
    return {
        str(r["id"]): Luogo(
            float(r["lon"]), float(r["lat"]), None if r["quota"] is None else float(r["quota"])
        )
        for r in rows
    }


async def bruciate(aoi_id: str, *, dal: date, al: date, copertura: float) -> set[str]:
    """Le celle di ``aoi_id`` coperte per almeno ``copertura`` da perimetri EFFIS del periodo."""
    async with acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT g.id FROM grid_cells g
             WHERE g.aoi_id = $3
               AND LEAST(1.0, {_VERITA[HazardType.WILDFIRE]}
                         / ST_Area(ST_Transform(g.geom, 3035))) >= $4
            """,
            dal,
            al,
            aoi_id,
            copertura,
            timeout=_TIMEOUT_S,
        )
    return {str(r["id"]) for r in rows}


#: Frane (#831): positiva la cella che contiene almeno un evento datato del
#: periodo; il dominio è ogni cella dell'AOI, perché il catalogo è un insieme
#: di punti e non una maschera di osservazione.
_FRANA = """
    EXISTS (
        SELECT 1 FROM landslide_events e
         WHERE e.geom && g.geom AND ST_Contains(g.geom, e.geom)
           AND e.event_time::date BETWEEN $1 AND $2
    )
"""


@dataclass(frozen=True, slots=True)
class CellaVerita:
    cell_id: str
    lon: float
    lat: float
    quota: float | None
    positiva: bool


async def verita_aoi(
    hazard: HazardType,
    aoi_id: str,
    *,
    dal: date,
    al: date,
    copertura: float,
    overlay: LandslideOverlay | None = None,
) -> list[CellaVerita]:
    """Le celle del dominio di ``aoi_id`` con la loro verità nel periodo.

    Per AOI e cella per cella: il test spaziale di ogni cella passa
    dall'indice della tabella degli eventi (``&&``) e tocca solo i poligoni
    che la toccano. Nessuna unione, nessuna geometria costruita su più celle.

    ``overlay``: le frane attraverso ``event_corrections`` (doppioni, date,
    comuni), lette una volta da chi misura più AOI; assente o vuoto, la
    lettura di sempre.
    """
    extra: list[object] = []
    if hazard is HazardType.LANDSLIDE:
        frana, extra = overlaid(_FRANA, overlay, 4)
        positiva, dominio = f"({frana})", "TRUE"
    elif hazard in _VERITA:
        positiva = f"(LEAST(1.0, {_VERITA[hazard]} / ST_Area(ST_Transform(g.geom, 3035))) >= $4)"
        dominio = _DOMINIO[hazard]
    else:
        raise ValueError(f"nessuna verità per {hazard.value}")
    sql = f"""
        SELECT g.id, ST_X(g.centroid) AS lon, ST_Y(g.centroid) AS lat,
               f.elevation_m AS quota, {positiva} AS positiva
          FROM grid_cells g
          LEFT JOIN cell_static_factors f ON f.cell_id = g.id
         WHERE g.aoi_id = $3 AND {dominio}
    """
    args: list[object] = [dal, al, aoi_id]
    if hazard is HazardType.LANDSLIDE:
        args += extra
    else:
        args.append(copertura)
    async with acquire() as conn:
        rows = await conn.fetch(sql, *args, timeout=_TIMEOUT_S)
    return [
        CellaVerita(
            cell_id=str(r["id"]),
            lon=float(r["lon"]),
            lat=float(r["lat"]),
            quota=None if r["quota"] is None else float(r["quota"]),
            positiva=bool(r["positiva"]),
        )
        for r in rows
    ]


async def valori_statici(aoi_id: str, feature: str) -> dict[str, float]:
    """Il valore di una colonna numerica di ``cell_static_factors`` per cella."""
    if feature not in await colonne_numeriche():
        raise ValueError(f"{feature!r} non è una colonna numerica di cell_static_factors")
    async with acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT f.cell_id, f.{feature}::float8 AS v
              FROM cell_static_factors f JOIN grid_cells g ON g.id = f.cell_id
             WHERE g.aoi_id = $1 AND f.{feature} IS NOT NULL
            """,
            aoi_id,
            timeout=_TIMEOUT_S,
        )
    return {str(r["cell_id"]): float(r["v"]) for r in rows}


async def punteggi_massimi(
    hazard: HazardType, aoi_id: str, *, dal: date, al: date
) -> dict[str, float]:
    """Il punteggio massimo di ogni cella di ``aoi_id`` nel periodo.

    Un giorno alla volta: ogni query tocca una sola partizione giornaliera di
    ``risk_assessments`` (potatura su ``computed_at``) e il massimo fra i
    giorni si fa qui. Una finestra lunga costa una lettura di partizione per
    giorno; i giorni già tolti dalla retention non costano niente.
    """
    massimi: dict[str, float] = {}
    async with acquire() as conn:
        celle_aoi = [
            str(r["id"])
            for r in await conn.fetch("SELECT id FROM grid_cells WHERE aoi_id = $1", aoi_id)
        ]
        giorno = dal
        while giorno <= al:
            rows = await conn.fetch(
                """
                SELECT cell_id, max(score) AS s FROM risk_assessments
                 WHERE hazard_type = $1::hazard_type AND horizon = '24h'
                   AND computed_at >= $2 AND computed_at < $3
                   AND cell_id = ANY($4::text[])
                 GROUP BY cell_id
                """,
                hazard.value,
                datetime.combine(giorno, time(), tzinfo=UTC),
                datetime.combine(giorno + timedelta(days=1), time(), tzinfo=UTC),
                celle_aoi,
                timeout=_TIMEOUT_S,
            )
            for r in rows:
                cella, s = str(r["cell_id"]), float(r["s"])
                if s > massimi.get(cella, -1.0):
                    massimi[cella] = s
            giorno += timedelta(days=1)
    return massimi
