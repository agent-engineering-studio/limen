-- 136 — quanto è rara, nel suo posto, la pioggia appena caduta (#848).
--
-- Il numero esiste già e non si ricalcola qui: dal 19/11/2026 (flood-v1.4.0,
-- `pluvial.observed.rarity` in `flood.yaml`) ogni giro orario dell'alluvione
-- legge la cumulata «Merging» del DPC su ogni cella e il suo tempo di ritorno
-- in quel posto (`dpc_radar.return_period`, climatologia del solo radar
-- 2018-2025, da 1 a 50 anni), e lo scrive nel breakdown della cella come
-- `factors.rain_observed_years`. `latest_risk` tiene l'ultimo giro di ogni
-- cella, sempre completo: la funzione legge lì, come `risk_at`.
--
-- Senza quel numero la cella è «non misurata» (`measured = false`), non
-- ordinaria: nessun fotogramma radar utilizzabile, una climatologia che lì
-- non c'è (mare, bordi), o il blocco `rarity` spento. La SPA la dipinge con
-- lo stesso grigio delle celle non valutate.
--
-- SECURITY DEFINER con il search_path fissato, come le altre funzioni delle
-- tile (078): `limen_tiles` non legge `grid_cells` né `latest_risk`. SQL
-- statico, nessun parametro oltre la tile.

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
    -- Il riquadro portato in 4326, non la colonna in 3857: così l'indice GIST
    -- resta usabile (lo stesso motivo di `risk_at`).
    WHERE g.geom && ST_Transform(bounds.b, 4326)
),
mvt AS (
    SELECT ST_AsMVTGeom(ST_Transform(c.geom, 3857), bounds.b) AS geom,
           c.id AS cell_id,
           round(q.anni, 1)::double precision AS years,
           q.anni IS NOT NULL AS measured
    FROM cells c
    JOIN latest_risk lr
      ON lr.cell_id = c.id AND lr.hazard_type = 'flood'::hazard_type
    CROSS JOIN bounds
    -- Letto una volta per cella, e solo se è un numero: un valore di un altro
    -- tipo è «non misurato», non un errore che fa cadere tutta la tile.
    CROSS JOIN LATERAL (
        SELECT CASE WHEN jsonb_typeof(lr.factors -> 'rain_observed_years') = 'number'
                    THEN (lr.factors -> 'rain_observed_years')::numeric END AS anni
    ) q
)
SELECT ST_AsMVT(mvt.*, 'public.rain_rarity_at', 4096, 'geom' ORDER BY mvt.cell_id)
FROM mvt;
$function$;

COMMENT ON FUNCTION public.rain_rarity_at(integer, integer, integer) IS
    'Tile della rarità della pioggia osservata: tempo di ritorno (anni) per cella dal breakdown alluvione; measured=false dove non si sa.';
