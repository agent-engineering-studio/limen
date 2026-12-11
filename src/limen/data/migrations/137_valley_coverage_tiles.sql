-- 137 — due livelli di contesto per cella, da dati che il database ha già (#848).
--
-- * `valley_height_at(z,x,y)`: quanti metri la cella sta sopra il fondo valle,
--   `cell_static_factors.quota_sul_fondo_m` (migrazione 089, passo
--   «quota_sul_fondo» del bootstrap statico): la quota media della cella meno
--   la più bassa della stessa regione entro ~3 km. Non è l'HAND vero (la quota
--   sul reticolo più vicino lungo il percorso dell'acqua): è la sua
--   approssimazione che Limen calcola, e la SPA la chiama così. NULL = DTM
--   assente o passo mai girato: `measured = false`, grigia, mai «fondo valle».
--
-- * `data_coverage_at(z,x,y)`: quanti dei dati statici per cella del catalogo
--   la cella ha. Le colonne sono esattamente quelle che conta la copertura per
--   comune di `/api/layers/coverage?istat=` (#991): le voci di
--   `config/dati.yaml` con una `colonna` contata sui valori
--   (`copertura_repo.comune_layers`). Un test unitario confronta l'elenco qui
--   sotto con il catalogo: una voce nuova lì chiede una migrazione nuova qui.
--   Una cella senza riga in `cell_static_factors` ha zero dati: è la risposta,
--   non un «non so».
--
-- SECURITY DEFINER con il search_path fissato, come le altre funzioni delle
-- tile (078, 136): `limen_tiles` non legge `grid_cells` né
-- `cell_static_factors`. SQL statico, nessun parametro oltre la tile.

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
           g.id AS cell_id,
           round(f.quota_sul_fondo_m)::double precision AS height_m,
           f.quota_sul_fondo_m IS NOT NULL AS measured
    FROM grid_cells g
    CROSS JOIN bounds
    LEFT JOIN cell_static_factors f ON f.cell_id = g.id
    -- Il riquadro portato in 4326, non la colonna in 3857: così l'indice GIST
    -- resta usabile (lo stesso motivo di `risk_at`).
    WHERE g.geom && ST_Transform(bounds.b, 4326)
)
SELECT ST_AsMVT(mvt.*, 'public.valley_height_at', 4096, 'geom' ORDER BY mvt.cell_id)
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
           g.id AS cell_id,
           q.present,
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
SELECT ST_AsMVT(mvt.*, 'public.data_coverage_at', 4096, 'geom' ORDER BY mvt.cell_id)
FROM mvt;
$function$;

COMMENT ON FUNCTION public.data_coverage_at(integer, integer, integer) IS
    'Tile della copertura dei dati statici per cella: quante delle 12 colonne del catalogo (config/dati.yaml) hanno un valore.';
