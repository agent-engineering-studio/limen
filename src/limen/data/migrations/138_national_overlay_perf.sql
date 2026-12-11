-- 138 — quadro nazionale e livelli per cella più leggeri (#884, verifica UI #848).
--
-- Misurato in produzione l'11/12/2026 (verifica della SPA nel browser, PR #1028):
--
-- * `/api/report/national` 26-37 s. Le «celle peggiori» per pericolo
--   (`top_risk_cells`) ordinavano tutto `latest_risk` del pericolo (312.550
--   righe, 1,4 GB di heap con il `factors`) per tenerne dieci: 2,1-2,9 s a
--   chiamata, quattro chiamate per report. L'indice qui sotto le dà in pochi
--   millisecondi: è parziale (`score IS NOT NULL`, l'unico caso che le letture
--   ordinate chiedono) e ha `cell_id` per lo spareggio dell'ORDER BY.
--
--   Non CONCURRENTLY: `limen.data.migrate` applica ogni file in una
--   transazione, e CREATE INDEX CONCURRENTLY non può starci. Il CREATE INDEX
--   semplice prende uno SHARE lock su `latest_risk`: le letture (mappa, API)
--   continuano, le scritture dello sweep aspettano la costruzione (una
--   scansione di ~1,4 GB e l'ordinamento di ~940k righe: stimati da secondi a
--   qualche decina di secondi). Nel deploy la applica `limen-core` all'avvio,
--   prima dello scheduler; se la applica un altro comando mentre il core
--   vecchio fa lo sweep, le sue scritture aspettano quel tempo, non falliscono.
--
-- * `rain_rarity_at`, `valley_height_at`, `data_coverage_at` (136, 137): una
--   tile z8 pesava ~700 KB, quasi metà era `cell_id`, una stringa diversa per
--   ognuna delle ~14.000 celle della tile, che la SPA non legge (il clic sulla
--   cella passa dal livello del rischio). Con 32 tile chieste insieme, e
--   pg_tileserv con quattro connessioni, la coda superava i 10 s del tile
--   server e arrivavano i 500. Qui escono senza `cell_id` (≈ 390 KB a z8),
--   senza l'ORDER BY che serviva solo a lui, e la copertura senza `present`
--   (la SPA colora su `share`). Valori, `measured` e grigio del «non misurato»
--   restano identici.
--
-- SECURITY DEFINER e search_path ripetuti: `CREATE OR REPLACE` li azzera
-- (vedi 078 e `test_le_funzioni_delle_tile_restano_security_definer`).

CREATE INDEX IF NOT EXISTS latest_risk_hazard_score_idx
    ON latest_risk (hazard_type, score DESC, cell_id)
    WHERE score IS NOT NULL;

CREATE OR REPLACE FUNCTION public.rain_rarity_at(z integer, x integer, y integer)
 RETURNS bytea
 LANGUAGE sql
 STABLE PARALLEL SAFE
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
WITH bounds AS (
    SELECT ST_TileEnvelope(z, x, y) AS b
),
cells AS (
    SELECT g.id, g.geom
    FROM grid_cells g, bounds
    WHERE g.geom && ST_Transform(bounds.b, 4326)
),
mvt AS (
    SELECT ST_AsMVTGeom(ST_Transform(c.geom, 3857), bounds.b) AS geom,
           round(q.anni, 1)::double precision AS years,
           q.anni IS NOT NULL AS measured
    FROM cells c
    JOIN latest_risk lr
      ON lr.cell_id = c.id AND lr.hazard_type = 'flood'::hazard_type
    CROSS JOIN bounds
    -- Un valore di un altro tipo è «non misurato», non un errore che fa
    -- cadere tutta la tile.
    CROSS JOIN LATERAL (
        SELECT CASE WHEN jsonb_typeof(lr.factors -> 'rain_observed_years') = 'number'
                    THEN (lr.factors -> 'rain_observed_years')::numeric END AS anni
    ) q
)
SELECT ST_AsMVT(mvt.*, 'public.rain_rarity_at', 4096, 'geom')
FROM mvt;
$function$;

COMMENT ON FUNCTION public.rain_rarity_at(integer, integer, integer) IS
    'Tile della rarità della pioggia osservata: tempo di ritorno (anni) per cella dal breakdown alluvione; measured=false dove non si sa.';

CREATE OR REPLACE FUNCTION public.valley_height_at(z integer, x integer, y integer)
 RETURNS bytea
 LANGUAGE sql
 STABLE PARALLEL SAFE
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
WITH bounds AS (
    SELECT ST_TileEnvelope(z, x, y) AS b
),
mvt AS (
    SELECT ST_AsMVTGeom(ST_Transform(g.geom, 3857), bounds.b) AS geom,
           round(f.quota_sul_fondo_m)::double precision AS height_m,
           f.quota_sul_fondo_m IS NOT NULL AS measured
    FROM grid_cells g
    CROSS JOIN bounds
    LEFT JOIN cell_static_factors f ON f.cell_id = g.id
    WHERE g.geom && ST_Transform(bounds.b, 4326)
)
SELECT ST_AsMVT(mvt.*, 'public.valley_height_at', 4096, 'geom')
FROM mvt;
$function$;

COMMENT ON FUNCTION public.valley_height_at(integer, integer, integer) IS
    'Tile della quota sul fondo valle (m, ≈ HAND) per cella da cell_static_factors.quota_sul_fondo_m; measured=false dove manca.';

CREATE OR REPLACE FUNCTION public.data_coverage_at(z integer, x integer, y integer)
 RETURNS bytea
 LANGUAGE sql
 STABLE PARALLEL SAFE
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
WITH bounds AS (
    SELECT ST_TileEnvelope(z, x, y) AS b
),
mvt AS (
    SELECT ST_AsMVTGeom(ST_Transform(g.geom, 3857), bounds.b) AS geom,
           round(q.present / 12.0, 2)::double precision AS share
    FROM grid_cells g
    CROSS JOIN bounds
    LEFT JOIN cell_static_factors f ON f.cell_id = g.id
    CROSS JOIN LATERAL (
        SELECT num_nonnulls(
            f.iffi_density_500,
            f.pai_class_norm,
            f.flood_hazard_norm,
            f.slope_deg,
            f.quota_sul_fondo_m,
            f.twi,
            f.landuse_code,
            f.imperviousness_norm,
            f.water_wetness_temp,
            f.wui_proximity_norm,
            f.distance_to_road_m,
            f.litho_weight
        ) AS present
    ) q
    WHERE g.geom && ST_Transform(bounds.b, 4326)
)
SELECT ST_AsMVT(mvt.*, 'public.data_coverage_at', 4096, 'geom')
FROM mvt;
$function$;

COMMENT ON FUNCTION public.data_coverage_at(integer, integer, integer) IS
    'Tile della copertura dei dati statici per cella: quota (share) delle 12 colonne del catalogo (config/dati.yaml) che hanno un valore.';
