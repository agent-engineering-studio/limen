"""Static-bootstrap orchestrator.

All computations that can be done in pure PostGIS run as a few set-based
SQL statements: vastly faster than per-cell loops in Python.

Heavy raster/vector ingest (DEM derivatives, CORINE, lithology) are
intentionally left as no-op log lines so the pipeline finishes cleanly
even when those datasets are not yet wired up.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace

from limen.core.logging import get_logger
from limen.core.scoring.regional_thresholds import load_regional_thresholds
from limen.data.db import acquire
from limen.data.repos import dataset_versions_repo
from limen.data.repos.aoi_repo import get_aoi
from limen.data.repos.cell_static_factors_repo import count_factors
from limen.integrations.static_bootstrap import fingerprint

log = get_logger(__name__)

# 500 m buffer in metres → degrees varies with latitude; for the Puglia /
# Basilicata pilot we use a constant approximation good to ~10 % at
# 41° N. The proper way is to reproject to EPSG:3035 — left as a later
# optimisation when the DEM pipeline lands and the metric CRS path is
# already established.
_BUFFER_DEG_500M_AT_41N = 500.0 / 111_320.0  # ≈ 0.00449

# Maximum distance (m) we consider for distance_to_iffi_m; further than
# this the cell is "not near any landslide" and we record this cap.
_DISTANCE_CAP_M = 50_000.0
# Lo stesso tetto in gradi, per l'impronta di IFFI: una frana entro 50 km
# dal confine cambia la distanza delle celle di confine. 75 km è un grado di
# longitudine alla punta nord dell'Italia, quindi il margine è per eccesso.
_DISTANCE_CAP_DEG = _DISTANCE_CAP_M / 75_000.0

# Per-statement timeout (s) for the batch spatial aggregations. Well above
# the pool's operational default; a one-shot bootstrap over the full grid
# and the national PAI mosaic can legitimately take minutes.
_BOOTSTRAP_STMT_TIMEOUT_S = 900.0


# ---------------------------------------------------------------------------
# SQL helpers
# ---------------------------------------------------------------------------
_SEED_CELLS_SQL = """
INSERT INTO cell_static_factors (cell_id)
SELECT id FROM grid_cells WHERE aoi_id = $1
ON CONFLICT (cell_id) DO NOTHING
"""

# Count IFFI features within ~500 m of each cell. We match against the cell
# POLYGON (g.geom), not its centroid: with 1 km cells a feature near a cell
# edge sits ~700 m from the centroid and would be missed by every cell
# (centroid+500 m leaves uncovered gaps), undercounting the inventory exactly
# where real landslides cluster. We stay in EPSG:4326 and match in degrees
# ($2) so the GiST index on iffi_landslides (iffi_geom_gix) accelerates
# ST_DWithin — wrapping both sides in ST_Transform (metric) would force a full
# seq scan (O(cells x features)), which times out on real IFFI volumes.
# ~500 m ≈ 0.0045° at Italian latitudes; the density proxy saturates at 3.
_IFFI_DENSITY_SQL = """
WITH counts AS (
    SELECT g.id AS cell_id,
           COUNT(i.id)::double precision AS iffi_count
    FROM grid_cells g
    LEFT JOIN iffi_landslides i
      ON ST_DWithin(g.geom, i.geom, $2)
    WHERE g.aoi_id = $1
    GROUP BY g.id
)
UPDATE cell_static_factors c
SET iffi_density_500 = counts.iffi_count,
    updated_at = now()
FROM counts
WHERE c.cell_id = counts.cell_id
"""

# Nearest-IFFI distance per cell (metres). Uses the KNN ``<->`` operator so
# the GiST index returns the single nearest feature per cell (index scan),
# then ST_Distance over geography gives the true metric distance for just
# that one. Capped at 50 km ($2) so cells with no nearby IFFI get a finite
# value instead of NULL.
_DISTANCE_TO_IFFI_SQL = """
WITH d AS (
    SELECT g.id AS cell_id,
           LEAST(
             COALESCE(
               (SELECT ST_Distance(g.centroid::geography, i.geom::geography)
                FROM iffi_landslides i
                ORDER BY g.centroid <-> i.geom
                LIMIT 1),
               $2::double precision
             ),
             $2::double precision
           ) AS dist
    FROM grid_cells g
    WHERE g.aoi_id = $1
)
UPDATE cell_static_factors c
SET distance_to_iffi_m = d.dist,
    updated_at = now()
FROM d
WHERE c.cell_id = d.cell_id
"""

# PAI: take the maximum normalised hazard class of any PAI polygon
# intersecting the cell. NULL if no polygon intersects.
# Frana (PAI): come l'idraulica qui sotto, si unisce al compagno suddiviso
# (migrazione 038) e non al mosaico grezzo. 36 poligoni sopra i 100.000
# vertici, il peggiore a 1,3 milioni: il loro bbox copre migliaia di celle,
# quindi l'indice li propone per ognuna e il test esatto si rifà ogni volta.
# Misurato su 200 celle della Toscana: 5.878 ms sul grezzo contro 133 ms
# sulla tabella suddivisa.
_PAI_CLASS_SQL = """
WITH p AS (
    SELECT g.id AS cell_id,
           MAX(pai.hazard_class_norm) AS pai_max
    FROM grid_cells g
    LEFT JOIN pai_hazard_subdiv pai
      ON ST_Intersects(g.geom, pai.geom)
    WHERE g.aoi_id = $1
    GROUP BY g.id
)
UPDATE cell_static_factors c
SET pai_class_norm = p.pai_max,
    updated_at = now()
FROM p
WHERE c.cell_id = p.cell_id
"""

# Righe entrate in pai_hazard prima della migrazione 038: si sanano una
# volta, idempotenti. Le nuove le tiene in passo pai_repo.upsert_many.
_PAI_SUBDIV_BACKFILL_SQL = """
INSERT INTO pai_hazard_subdiv (id, hazard_class, hazard_class_norm, geom)
SELECT p.id, p.hazard_class, p.hazard_class_norm,
       ST_Subdivide(ST_CollectionExtract(ST_MakeValid(p.geom), 3), 256)
FROM pai_hazard p
WHERE NOT EXISTS (SELECT 1 FROM pai_hazard_subdiv s WHERE s.id = p.id)
"""

# Rows synced into flood_hazard before migration 014 have no subdivided
# parts yet — heal them once, idempotently. Newly upserted rows are kept in
# lockstep by flood_repo.upsert_many.
_FLOOD_SUBDIV_BACKFILL_SQL = """
INSERT INTO flood_hazard_subdiv (id, hazard_class, hazard_class_norm, geom)
SELECT f.id, f.hazard_class, f.hazard_class_norm,
       ST_Subdivide(ST_CollectionExtract(ST_MakeValid(f.geom), 3), 256)
FROM flood_hazard f
WHERE NOT EXISTS (SELECT 1 FROM flood_hazard_subdiv s WHERE s.id = f.id)
"""

# Idraulica (flood): most-severe hydraulic-hazard polygon intersecting the
# cell → flood_hazard_norm + class (drives the engine's H component). NULL
# when no polygon intersects, so H stays 0 there — byte-identical baseline.
# Joins the subdivided companion, not flood_hazard: the raw mosaic has
# polygons with ~3.7M vertices whose bboxes cover thousands of cells, which
# blew the 900 s statement timeout.
_FLOOD_HAZARD_SQL = """
WITH f AS (
    SELECT g.id AS cell_id,
           MAX(fh.hazard_class_norm) AS flood_max,
           (array_agg(fh.hazard_class ORDER BY fh.hazard_class_norm DESC NULLS LAST))[1]
             AS flood_cls
    FROM grid_cells g
    LEFT JOIN flood_hazard_subdiv fh
      ON ST_Intersects(g.geom, fh.geom)
    WHERE g.aoi_id = $1
    GROUP BY g.id
)
UPDATE cell_static_factors c
SET flood_hazard_norm = f.flood_max,
    flood_hazard_class = f.flood_cls,
    updated_at = now()
FROM f
WHERE c.cell_id = f.cell_id
"""


# Distanza (m) dal centroide cella alla rete OSM più vicina, per kind.
# Il KNN ``<->`` ordina in gradi, che a ~41°N sono anisotropi (1° di
# longitudine ≈ 0.75° di latitudine in metri): il più vicino in gradi
# può non esserlo in metri, e con la banda strong a 250 m l'errore
# cambia fascia. Quindi: 10 candidati dall'indice GiST parziale (index
# scan), vincitore scelto con ST_Distance su geography. Cap a 50 km ($2).
_DISTANCE_TO_ROAD_SQL = """
WITH d AS (
    SELECT g.id AS cell_id, near.cls,
           LEAST(COALESCE(near.dist, $2::double precision), $2::double precision) AS dist
    FROM grid_cells g
    LEFT JOIN LATERAL (
        SELECT q.class AS cls,
               ST_Distance(g.centroid::geography, q.geom::geography) AS dist
        FROM (
            SELECT o.class, o.geom
            FROM osm_infrastructure o
            WHERE o.kind = 'road'
            ORDER BY g.centroid <-> o.geom
            LIMIT 10
        ) q
        ORDER BY ST_Distance(g.centroid::geography, q.geom::geography)
        LIMIT 1
    ) near ON true
    WHERE g.aoi_id = $1
)
UPDATE cell_static_factors c
SET distance_to_road_m = d.dist,
    nearest_road_class = d.cls,
    updated_at = now()
FROM d
WHERE c.cell_id = d.cell_id
"""

_DISTANCE_TO_RAIL_SQL = """
WITH d AS (
    SELECT g.id AS cell_id,
           LEAST(COALESCE(near.dist, $2::double precision), $2::double precision) AS dist
    FROM grid_cells g
    LEFT JOIN LATERAL (
        SELECT ST_Distance(g.centroid::geography, q.geom::geography) AS dist
        FROM (
            SELECT o.geom
            FROM osm_infrastructure o
            WHERE o.kind = 'rail'
            ORDER BY g.centroid <-> o.geom
            LIMIT 10
        ) q
        ORDER BY ST_Distance(g.centroid::geography, q.geom::geography)
        LIMIT 1
    ) near ON true
    WHERE g.aoi_id = $1
)
UPDATE cell_static_factors c
SET distance_to_rail_m = d.dist,
    updated_at = now()
FROM d
WHERE c.cell_id = d.cell_id
"""


# Interfaccia urbano-vegetazione (#62).
#
# Una cella è *di interfaccia* quando è urbana (CLC 1xx) e confina con una
# cella vegetata (CLC 3xx). Non "urbana" e basta: un isolato circondato da
# altri isolati non ha bosco da cui prendere fuoco, ed è la distinzione che
# separa questo termine dal `near_urban` che le frane già usano.
#
# Ogni cella riceve poi la prossimità all'interfaccia più vicina, lineare e
# azzerata oltre il raggio: 1 sull'interfaccia, 0 a `$2` metri.
# Le celle dell'AOI in una tabella temporanea con i suoi indici. La versione
# precedente teneva tutto in CTE: senza indici, l'`EXISTS` con `ST_Intersects`
# diventava un prodotto cartesiano di test geometrici (~15k x 15k per AOI) e
# la query moriva nel timeout del pool. Non si era mai visto perché il passo
# si saltava finché `landuse_code` era vuoto.
_WUI_TEMP_SQL = """
CREATE TEMP TABLE _wui_cells ON COMMIT DROP AS
SELECT g.id, g.row_idx, g.col_idx, ST_Centroid(g.geom) AS centroid, c.landuse_code
FROM grid_cells g
JOIN cell_static_factors c ON c.cell_id = g.id
WHERE g.aoi_id = $1
"""

_WUI_TEMP_INDEX_SQL = """
CREATE INDEX ON _wui_cells (row_idx, col_idx);
CREATE INDEX ON _wui_cells USING GIST (centroid);
ANALYZE _wui_cells;
"""

# L'adiacenza si legge dagli indici di riga e colonna, non dalla geometria: la
# griglia è regolare, quindi due celle confinano se differiscono di al più uno
# su entrambi gli assi. È un confronto fra interi al posto di un test
# topologico, e dà lo stesso risultato su una griglia che per costruzione non
# ha buchi né sovrapposizioni.
_WUI_INTERFACE_SQL = """
CREATE TEMP TABLE _wui_interface ON COMMIT DROP AS
SELECT DISTINCT u.id, u.centroid
FROM _wui_cells u
JOIN _wui_cells v
  ON abs(v.row_idx - u.row_idx) <= 1
 AND abs(v.col_idx - u.col_idx) <= 1
 AND v.id <> u.id
WHERE u.landuse_code LIKE '1%'
  AND v.landuse_code LIKE '3%'
"""

_WUI_INTERFACE_INDEX_SQL = """
CREATE INDEX ON _wui_interface USING GIST (centroid);
ANALYZE _wui_interface;
"""

# Con l'indice GiST sui centroidi dell'interfaccia il `<->` è una vera ricerca
# del vicino più prossimo invece di una scansione per cella.
_WUI_PROXIMITY_SQL = """
UPDATE cell_static_factors c
SET wui_proximity_norm = prox.wui,
    updated_at = now()
FROM (
    SELECT cl.id AS cell_id,
           CASE
               WHEN near.dist IS NULL THEN 0.0
               ELSE GREATEST(0.0, 1.0 - near.dist / $1)
           END AS wui
    FROM _wui_cells cl
    LEFT JOIN LATERAL (
        SELECT ST_Distance(cl.centroid::geography, i.centroid::geography) AS dist
        FROM _wui_interface i
        ORDER BY cl.centroid <-> i.centroid
        LIMIT 1
    ) near ON near.dist <= $1
) prox
WHERE c.cell_id = prox.cell_id
"""

#: Oltre ~3 km dall'interfaccia il fronte non è più un problema di
#: protezione dell'abitato ma di lotta in bosco: due priorità diverse.
_WUI_RADIUS_M = 3000.0


async def compute_wui_proximity_for_aoi(aoi_id: str) -> None:
    """Fill ``wui_proximity_norm`` for one AOI.

    A clean no-op until CORINE has populated ``landuse_code``: the column
    stays NULL, which the wildfire exposure term reads as *unknown* and
    ignores — different from 0, which would mean "far from any interface".
    """
    async with acquire() as conn:
        coded = await conn.fetchval(
            """
            SELECT count(*) FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1 AND c.landuse_code IS NOT NULL
            """,
            aoi_id,
        )
        if not coded:
            log.info("static_bootstrap.wui.skip", aoi_id=aoi_id, reason="no landuse_code")
            return
        # In transazione: le tabelle temporanee sono `ON COMMIT DROP`, quindi
        # devono vivere abbastanza da servire l'UPDATE finale.
        async with conn.transaction():
            await conn.execute(_WUI_TEMP_SQL, aoi_id, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
            await conn.execute(_WUI_TEMP_INDEX_SQL, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
            await conn.execute(_WUI_INTERFACE_SQL, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
            await conn.execute(_WUI_INTERFACE_INDEX_SQL, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
            await conn.execute(_WUI_PROXIMITY_SQL, _WUI_RADIUS_M, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
        log.info("static_bootstrap.wui.done", aoi_id=aoi_id, cells_with_landuse=coded)


# Vicinanza ad abitati (CORINE 11x) e infrastrutture (12x), per l'esposizione
# degli avvisi (#473). Era solo nell'UPDATE della migrazione 021, che su
# un'installazione nuova gira prima di CORINE: `false` su ogni cella d'Italia,
# per sempre. Stesso raggio della 021 (0,02°, ~2 km): cambiarlo vuol dire
# incrementare `STEP_VERSION["vicinanza"]`.
#
# Le celle urbane si cercano anche fuori dall'AOI (un paese oltre il confine è
# vicino quanto uno dentro), e per la stessa ragione il passo riscrive anche le
# celle delle regioni accanto che cadono nel suo riquadro allargato. Le regioni
# si caricano una alla volta: senza questo, una regione calcolata prima che
# CORINE arrivasse nella vicina terrebbe `false` sul confine, e la sua impronta
# (che è quella di CORINE) non cambierebbe mai più. Così l'esito non dipende
# dall'ordine: l'ultima delle due regioni a passare corregge il confine.
_VICINANZA_SQL = """
UPDATE cell_static_factors f
SET near_urban = v.urb, near_infra = v.inf, updated_at = now()
FROM (
    SELECT n.id,
           EXISTS (SELECT 1 FROM grid_cells u
                   JOIN cell_static_factors uf ON uf.cell_id = u.id
                   WHERE ST_DWithin(u.geom, n.geom, $2) AND uf.landuse_code LIKE '11%') AS urb,
           EXISTS (SELECT 1 FROM grid_cells u
                   JOIN cell_static_factors uf ON uf.cell_id = u.id
                   WHERE ST_DWithin(u.geom, n.geom, $2) AND uf.landuse_code LIKE '12%') AS inf
    FROM grid_cells n
    JOIN aoi a ON a.id = $1
    WHERE n.geom && ST_Expand(a.bbox, $2)
) v
WHERE f.cell_id = v.id
  AND (f.near_urban, f.near_infra) IS DISTINCT FROM (v.urb, v.inf)
"""

_VICINANZA_GRADI = 0.02


async def compute_exposure_neighbourhood_for_aoi(aoi_id: str) -> None:
    """Fill ``near_urban`` / ``near_infra`` for one AOI from ``landuse_code``.

    Without CORINE the step is a no-op: the columns keep their default
    ``false``, and the catalogue counts only ``true`` cells, so the layer
    reads as missing rather than as "nothing nearby".
    """
    async with acquire() as conn:
        coded = await conn.fetchval(
            """
            SELECT count(*) FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1 AND c.landuse_code IS NOT NULL
            """,
            aoi_id,
        )
        if not coded:
            log.info("static_bootstrap.vicinanza.skip", aoi_id=aoi_id, reason="no landuse_code")
            return
        esito = await conn.execute(
            _VICINANZA_SQL, aoi_id, _VICINANZA_GRADI, timeout=_BOOTSTRAP_STMT_TIMEOUT_S
        )
        log.info("static_bootstrap.vicinanza.done", aoi_id=aoi_id, aggiornate=esito)


# Quota sul fondo valle (#469): la quota della cella meno la più bassa entro
# `_FONDO_CELLE` righe e colonne, nella stessa regione. Gli indici e non la
# geometria, come il WUI: la griglia è regolare. Dentro la regione e non oltre
# il confine perché è la definizione misurata contro gli eventi EMS; cambiarla,
# o cambiare il raggio, vuol dire rifare la misura e incrementare
# `STEP_VERSION["quota_sul_fondo"]`.
_QUOTA_SUL_FONDO_SQL = """
UPDATE cell_static_factors f
SET quota_sul_fondo_m = v.q, updated_at = now()
FROM (
    SELECT g.id, fc.elevation_m - min(fu.elevation_m) AS q
    FROM grid_cells g
    JOIN cell_static_factors fc ON fc.cell_id = g.id AND fc.elevation_m IS NOT NULL
    JOIN grid_cells u
      ON u.aoi_id = g.aoi_id
     AND u.row_idx BETWEEN g.row_idx - $2 AND g.row_idx + $2
     AND u.col_idx BETWEEN g.col_idx - $2 AND g.col_idx + $2
    JOIN cell_static_factors fu ON fu.cell_id = u.id AND fu.elevation_m IS NOT NULL
    WHERE g.aoi_id = $1
    GROUP BY g.id, fc.elevation_m
) v
WHERE f.cell_id = v.id
  AND f.quota_sul_fondo_m IS DISTINCT FROM v.q
"""

_FONDO_CELLE = 3


async def compute_quota_sul_fondo_for_aoi(aoi_id: str) -> None:
    """Fill ``quota_sul_fondo_m`` for one AOI from ``elevation_m``.

    Without the DTM the column stays NULL: unknown, which the flood engine's
    terrain block ignores rather than reading as "on the valley floor".
    """
    async with acquire() as conn:
        esito = await conn.execute(
            _QUOTA_SUL_FONDO_SQL, aoi_id, _FONDO_CELLE, timeout=_BOOTSTRAP_STMT_TIMEOUT_S
        )
    log.info("static_bootstrap.quota_sul_fondo.done", aoi_id=aoi_id, aggiornate=esito)


async def compute_flow_graph_for_aoi(aoi_id: str) -> int:
    """Build ``cell_flow_graph`` for one AOI from ``elevation_m`` (#831).

    Una lettura per AOI (indici, centroide in 3035 e 4326, quota: nessuna
    geometria oltre al punto) e una ``COPY``; il grafo si costruisce in Python
    (`limen.core.geo_graph`). Senza DTM nessuna cella ha quota e il grafo resta
    vuoto: «non costruito», non «nessun fiume».
    """
    from limen.core.geo_graph import build_flow_graph
    from limen.data.repos import flow_graph_repo
    from limen.integrations.openmeteo.flood import NODE_SPACING_DEG

    cells = await flow_graph_repo.load_cells(aoi_id)
    edges = build_flow_graph(cells, node_spacing=NODE_SPACING_DEG)
    written = await flow_graph_repo.replace_for_aoi(aoi_id, edges)
    log.info(
        "static_bootstrap.flow_graph.done",
        aoi_id=aoi_id,
        cells=len(cells),
        edges=written,
        outlets=sum(1 for e in edges if e.downstream_cell_id is None),
    )
    return written


async def compute_osm_distances_for_aoi(aoi_id: str) -> None:
    """Fill distance_to_road_m / distance_to_rail_m for one AOI.

    Skips a kind entirely when osm_infrastructure has no rows for it —
    the columns stay NULL and the exposure factor degrades to the
    CORINE flags.
    """
    for kind, sql in (("road", _DISTANCE_TO_ROAD_SQL), ("rail", _DISTANCE_TO_RAIL_SQL)):
        async with acquire() as conn:
            count = await conn.fetchval(
                "SELECT count(*) FROM osm_infrastructure WHERE kind = $1", kind
            )
            if not count:
                log.info("static_bootstrap.osm_distance.skip", aoi_id=aoi_id, kind=kind)
                continue
            await conn.execute(sql, aoi_id, _DISTANCE_CAP_M, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
            log.info(
                "static_bootstrap.osm_distance.done",
                aoi_id=aoi_id,
                kind=kind,
                network_features=count,
            )


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    """Esito del bootstrap per un AOI.

    `summary` e' la riga che `make up` stampa: dice cosa ha saltato e perche',
    che e' l'unica difesa contro un passo idempotente che tace (#101).
    """

    cells_with_factors: int
    recomputed: int
    skipped: int
    summary: str


async def bootstrap_static_for_aoi(aoi_id: str, *, force: bool = False) -> BootstrapResult:
    """Run the achievable static-bootstrap steps for ``aoi_id``.

    Ogni passo si salta se la **sorgente non è cambiata** (#101): il modulo
    `fingerprint` registra per `(aoi, passo)` un'impronta che tiene dentro la
    sorgente, il numero di celle dell'AOI e una versione di codice del passo.
    Prima era idempotente nel risultato ma non nel costo — un'ora e mezza a
    ogni esecuzione sulle 312.000 celle nazionali — ed è il motivo per cui non
    stava dentro `make up`.

    ``force`` ricalcola comunque: serve quando cambia qualcosa che l'impronta
    non vede e che `STEP_VERSION` non ha colto.

    Returns counters of cells touched per stage.
    """
    aoi = await get_aoi(aoi_id)
    if aoi is None:
        raise ValueError(f"AOI not found: {aoi_id!r}")

    gate = await fingerprint.StepGate.create(aoi_id, force=force)

    # GeoServer PostGIS is the authoritative source of the ISPRA landslide
    # inventory + PAI hazard. When GEOSERVER_SOURCE__DB_DSN is set, refresh
    # iffi_landslides / pai_hazard from it before the per-cell aggregation;
    # otherwise this is a clean no-op and the existing tables are used as-is.
    from limen.integrations.geoserver_source import sync_geoserver_source_for_aoi

    # Il sync da GeoServer non passa dal gate: è lui a **produrre** le tabelle
    # su cui le impronte dei passi successivi si calcolano, e ha già una
    # propria idempotenza. Saltarlo qui vorrebbe dire misurare una sorgente
    # vecchia di un giro.
    gs_counts = await sync_geoserver_source_for_aoi(aoi_id)
    if gs_counts["iffi"] or gs_counts["pai"] or gs_counts.get("flood"):
        log.info("static_bootstrap.geoserver_source", aoi_id=aoi_id, **gs_counts)
    if gs_counts.get("mancanti"):
        # Il bootstrap continua con le tabelle che ci sono (#665): le celle
        # perdono un termine, e il riepilogo data-quality lo dice.
        log.warning(
            "static_bootstrap.geoserver_source_incompleto",
            aoi_id=aoi_id,
            mancanti=gs_counts["mancanti"],
        )

    # La griglia va seminata comunque: è la tabella su cui ogni altro passo
    # scrive, costa un INSERT ... ON CONFLICT DO NOTHING, e gateggiarla
    # significherebbe che un AOI nuovo non ha righe su cui lavorare.
    async with acquire() as conn:
        result_seed = await conn.execute(_SEED_CELLS_SQL, aoi_id)
        log.info("static_bootstrap.seed_cells", aoi_id=aoi_id, result=result_seed)

    iffi_fp = await fingerprint.of_tables(
        "iffi_landslides", aoi_id=aoi_id, margine_gradi=_DISTANCE_CAP_DEG
    )
    if await gate.needs("iffi", iffi_fp):
        # Outside the factors transaction: the backfill's work stays committed
        # even if a later aggregation times out and rolls back.
        async with acquire() as conn, conn.transaction():
            await conn.execute(
                _IFFI_DENSITY_SQL,
                aoi_id,
                _BUFFER_DEG_500M_AT_41N,
                timeout=_BOOTSTRAP_STMT_TIMEOUT_S,
            )
            await conn.execute(
                _DISTANCE_TO_IFFI_SQL, aoi_id, _DISTANCE_CAP_M, timeout=_BOOTSTRAP_STMT_TIMEOUT_S
            )
        await gate.done("iffi", **iffi_fp.details)

    pai_fp = await fingerprint.of_sync("pai", aoi_id) or await fingerprint.of_tables(
        "pai_hazard", aoi_id=aoi_id
    )
    if await gate.needs("pai", pai_fp):
        async with acquire() as conn:
            await conn.execute(_PAI_SUBDIV_BACKFILL_SQL, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
        async with acquire() as conn, conn.transaction():
            await conn.execute(_PAI_CLASS_SQL, aoi_id, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
        await gate.done("pai", **pai_fp.details)

    flood_fp = await fingerprint.of_sync("flood", aoi_id) or await fingerprint.of_tables(
        "flood_hazard", aoi_id=aoi_id
    )
    if await gate.needs("flood_hazard", flood_fp):
        async with acquire() as conn:
            await conn.execute(_FLOOD_SUBDIV_BACKFILL_SQL, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
        async with acquire() as conn, conn.transaction():
            await conn.execute(_FLOOD_HAZARD_SQL, aoi_id, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
        await gate.done("flood_hazard", **flood_fp.details)

    # Densità storica del fuoco (#66). No-op pulito con `fire_events` vuota:
    # la colonna resta a 0, che qui è un'informazione ("nessun hotspot
    # rilevato") e non un "layer non caricato". Popolarla richiede
    # `limen ingest-fire-history`.
    from limen.data.repos import fire_events_repo

    # `require_rows=False`: una `fire_events` vuota non e' una sorgente
    # mancante, e' "nessun hotspot rilevato" — e la densita' a zero e' quella
    # l'informazione. Il passo gira, e si salta solo se gli eventi sono gli
    # stessi del giro prima.
    fire_fp = await fingerprint.of_tables("fire_events", require_rows=False)
    if await gate.needs("fire_density", fire_fp):
        await fire_events_repo.refresh_density(aoi_id, timeout=_BOOTSTRAP_STMT_TIMEOUT_S)
        await gate.done("fire_density", **fire_fp.details)

    # Distanze dalla rete OSM (strade/ferrovie) — no-op finché
    # `sync_osm_infrastructure` non ha popolato osm_infrastructure.
    osm_fp = await fingerprint.of_tables("osm_infrastructure")
    if await gate.needs("osm_distance", osm_fp):
        await compute_osm_distances_for_aoi(aoi_id)
        await gate.done("osm_distance", **osm_fp.details)

    # DEM derivatives — runs when LIMEN_DEM_RASTER points at a GeoTIFF
    # (e.g. TINITALY 10 m). With the env var unset the step is a clean
    # no-op + structured log; the AOI keeps progressing.
    from limen.integrations.dem import sync_dem_for_aois
    from limen.integrations.dem.sync_job import DEM_RASTER_ENV

    dem_fp = fingerprint.of_env_file(DEM_RASTER_ENV)
    if await gate.needs("dem", dem_fp):
        dem_written = await sync_dem_for_aois(aoi_ids=[aoi_id])
        if dem_written:
            log.info(
                "static_bootstrap.dem_done",
                aoi_id=aoi_id,
                rows_written=dem_written,
            )
        await gate.done("dem", rows_written=dem_written, **dem_fp.details)
    # Dopo il DEM, perché legge `elevation_m`; la sua impronta è quella del DEM,
    # come il WUI con CORINE: il dato deriva da lì e va rifatto solo con lui.
    if await gate.needs("quota_sul_fondo", dem_fp):
        await compute_quota_sul_fondo_for_aoi(aoi_id)
        await gate.done("quota_sul_fondo")
    # Il grafo di drenaggio (#831): stessa impronta, legge la stessa quota.
    # Nessun motore lo legge; serve alle misure dei segnali a monte.
    if await gate.needs("flow_graph", dem_fp):
        edges = await compute_flow_graph_for_aoi(aoi_id)
        await gate.done("flow_graph", edges=edges)
    # TWI (#712): stessa sorgente, più i parametri di `config/twi.yaml`, che
    # fanno parte dell'impronta come i pesi litologici del passo geologico.
    from limen.integrations.dem.twi import load_twi_config, sync_twi_for_aois

    twi_fp = dem_fp
    if dem_fp.available:
        twi_fp = replace(
            dem_fp, parts=(*dem_fp.parts, f"config={load_twi_config().model_dump_json()}")
        )
    if await gate.needs("twi", twi_fp):
        twi_written = await sync_twi_for_aois(aoi_ids=[aoi_id])
        await gate.done("twi", rows_written=twi_written, **dem_fp.details)
    # CORINE Land Cover — runs when LIMEN_CORINE_RASTER points at a
    # categorical GeoTIFF (e.g. CLC2018 100 m mosaic).
    from limen.integrations.corine import sync_corine_for_aois
    from limen.integrations.corine.sync_job import CORINE_RASTER_ENV

    corine_fp = fingerprint.of_env_file(CORINE_RASTER_ENV)
    corine_ran = await gate.needs("corine", corine_fp)
    if corine_ran:
        corine_written = await sync_corine_for_aois(aoi_ids=[aoi_id])
        if corine_written:
            log.info(
                "static_bootstrap.corine_done",
                aoi_id=aoi_id,
                rows_written=corine_written,
            )
        await gate.done("corine", rows_written=corine_written, **corine_fp.details)

    # Dopo CORINE, perché legge `landuse_code`: invertirli lascerebbe la
    # colonna WUI ferma di un giro rispetto alla copertura del suolo. Per la
    # stessa ragione la sua impronta è quella di CORINE: il WUI non ha una
    # sorgente propria, deriva da `landuse_code`, quindi va rifatto quando
    # cambia quella e mai da solo.
    if await gate.needs("wui", corine_fp):
        await compute_wui_proximity_for_aoi(aoi_id)
        await gate.done("wui")
    if await gate.needs("vicinanza", corine_fp):
        await compute_exposure_neighbourhood_for_aoi(aoi_id)
        await gate.done("vicinanza")

    # CLMS Imperviousness — gira quando LIMEN_IMPERVIOUSNESS_RASTER punta a un
    # GeoTIFF; senza, no-op pulito con log strutturato, come DEM e CORINE.
    from limen.integrations.imperviousness import sync_imperviousness_for_aois
    from limen.integrations.imperviousness.sync_job import IMPERVIOUSNESS_RASTER_ENV

    imperv_fp = fingerprint.of_env_file(IMPERVIOUSNESS_RASTER_ENV)
    if imperv_fp.available:
        # Il mare viene da CORINE: se quel file arriva dopo, o cambia, la media va rifatta.
        mare = fingerprint.of_env_file(CORINE_RASTER_ENV)
        if mare.available:
            imperv_fp = replace(
                imperv_fp,
                parts=(*imperv_fp.parts, *mare.parts),
                details={**imperv_fp.details, "corine": mare.details["path"]},
            )
        else:
            # Neanche con --force: la media col mare resterebbe, perché al ritorno di CORINE
            # la sua versione risulta già calcolata.
            fatto = await dataset_versions_repo.latest(
                fingerprint.SOURCE, f"imperviousness:{aoi_id}"
            )
            if fatto is not None and fatto.metadata.get("corine"):
                imperv_fp = fingerprint.missing(
                    f"{CORINE_RASTER_ENV} manca: resta la media sulla sola terra"
                )
    if await gate.needs("imperviousness", imperv_fp):
        try:
            imperv_written = await sync_imperviousness_for_aois(aoi_ids=[aoi_id])
        except (OSError, ValueError) as errore:
            log.error("static_bootstrap.imperviousness_fallito", aoi_id=aoi_id, errore=str(errore))
        else:
            if imperv_written:
                log.info(
                    "static_bootstrap.imperviousness_done",
                    aoi_id=aoi_id,
                    rows_written=imperv_written,
                )
            # Un raster che non copre la regione lascia i valori di prima: segnarlo come
            # fatto darebbe loro l'etichetta della mappa nuova.
            if imperv_written or not os.environ.get(IMPERVIOUSNESS_RASTER_ENV):
                await gate.done("imperviousness", rows_written=imperv_written, **imperv_fp.details)

    # HRL WaterWetness (#420) — stesso contratto: senza raster, skip pulito.
    from limen.integrations.water_wetness import sync_water_wetness_for_aois
    from limen.integrations.water_wetness.sync_job import WATER_WETNESS_RASTER_ENV

    ww_fp = fingerprint.of_env_file(WATER_WETNESS_RASTER_ENV)
    if await gate.needs("water_wetness", ww_fp):
        ww_written = await sync_water_wetness_for_aois(aoi_ids=[aoi_id])
        if ww_written:
            log.info(
                "static_bootstrap.water_wetness_done",
                aoi_id=aoi_id,
                rows_written=ww_written,
            )
        await gate.done("water_wetness", rows_written=ww_written, **ww_fp.details)

    # ISPRA Carta Geologica — vector shapefile + faults; runs when
    # LIMEN_GEOLOGICAL_SHAPEFILE points at a polygon file.
    from limen.integrations.geological import sync_geological_for_aois
    from limen.integrations.geological.sync_job import LITHO_SHAPEFILE_ENV, litho_field

    geo_fp = fingerprint.of_env_file(LITHO_SHAPEFILE_ENV)
    if geo_fp.available:
        # La colonna letta e i pesi di `landslide.yaml` fanno parte della
        # sorgente: cambiarli deve ricalcolare, come cambiare il file (#471).
        pesi = load_regional_thresholds().static.lithology
        geo_fp = replace(
            geo_fp,
            parts=(*geo_fp.parts, f"campo={litho_field()}", f"pesi={pesi.model_dump_json()}"),
        )
    if await gate.needs("geological", geo_fp):
        geo_written = await sync_geological_for_aois(aoi_ids=[aoi_id])
        if geo_written:
            log.info(
                "static_bootstrap.geological_done",
                aoi_id=aoi_id,
                rows_written=geo_written,
            )
        await gate.done("geological", rows_written=geo_written, **geo_fp.details)

    # Quota di coltivi sotto il fuoco (#714), da `firms_client.cell_stats`.
    # Ultimo: nessun motore la legge, e un errore di lettura delle tile non
    # deve fermare i passi che servono al punteggio. Skip pulito senza le
    # tile WorldCover dell'init (`limen worldcover-sync`).
    from limen.integrations.firms import celle

    crop_fp = await celle.impronta(aoi_id)
    if await gate.needs("crop_burning", crop_fp):
        try:
            await celle.aggiorna_quota_coltivi(aoi_id)
        except (OSError, ValueError, celle.GrigliaDiversaError) as errore:
            log.error("static_bootstrap.crop_burning_fallito", aoi_id=aoi_id, errore=str(errore))
        else:
            await gate.done("crop_burning", **crop_fp.details)

    total = await count_factors()
    log.info(
        "static_bootstrap.done",
        aoi_id=aoi_id,
        factor_rows=total,
        recomputed=sum(1 for o in gate.outcomes if o.ran),
        skipped=sum(1 for o in gate.outcomes if not o.ran),
    )
    return BootstrapResult(
        cells_with_factors=total,
        recomputed=sum(1 for o in gate.outcomes if o.ran),
        skipped=sum(1 for o in gate.outcomes if not o.ran),
        summary=gate.summary(),
    )
