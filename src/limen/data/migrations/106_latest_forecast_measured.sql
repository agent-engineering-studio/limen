-- 106 — la previsione corrente dice quando non è misurata (#345).
--
-- Il 4/12/2026 Open-Meteo era spento e le corse delle frane hanno messo il
-- 34 % delle celle a Moderato, uguale a +24, +48 e +72 h: la sola
-- predisposizione statica. `latest_forecast` non aveva modo di dirlo, e
-- `forecast_at` scriveva `measured = true` su ogni cella: la mappa del futuro
-- mostrava come previsione ciò che era un dato mancante.
--
-- Come `latest_risk.measured` (053): NULL = misurato, chi scriveva prima non
-- cambia significato. La corsa scrive ora anche le celle non misurate sotto
-- Moderato, perché la mappa le mostri grigie e non le lasci vuote, cioè
-- «previste sotto Moderato». Chi conta (regioni, comuni, popup) le esclude,
-- come per l'adesso.

ALTER TABLE latest_forecast ADD COLUMN IF NOT EXISTS measured boolean;

-- Con il meteo giù la tabella passa da poche migliaia di righe a qualche
-- milione (ogni cella non misurata, tre orizzonti): i lettori che la
-- scorrono tutta (picco per regione, priorità prevista per comune) leggono
-- solo le misurate, con lo stesso predicato.
CREATE INDEX IF NOT EXISTS latest_forecast_misurate_idx
    ON latest_forecast (hazard_type, horizon_h, score DESC)
    INCLUDE (cell_id, target_at)
    WHERE measured IS NOT FALSE;

-- Uguale a 060, salvo `measured` letto dalla riga e, a parità di cella con
-- più pericoli, una riga misurata prima di una non misurata: un pericolo
-- previsto davvero dice più di uno che non si sa. SECURITY DEFINER e
-- search_path ripetuti: CREATE OR REPLACE li azzera, e 078 li aveva messi.
CREATE OR REPLACE FUNCTION public.forecast_at(
    z integer, x integer, y integer,
    p_horizon integer DEFAULT 24,
    p_hazard text DEFAULT NULL
) RETURNS bytea
 LANGUAGE plpgsql
 STABLE PARALLEL SAFE
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
DECLARE
    out bytea;
BEGIN
    EXECUTE $q$
    WITH bounds AS (
        SELECT ST_TileEnvelope($1, $2, $3) AS b
    ),
    cells AS (
        SELECT g.id, g.geom
        FROM grid_cells g, bounds
        WHERE g.geom && ST_Transform(bounds.b, 4326)
    ),
    per_cella AS (
        SELECT lf.cell_id,
               c.geom,
               lf.hazard_type::text AS hazard,
               lf.score,
               lf.class,
               lf.measured IS NOT FALSE AS measured,
               lf.target_at,
               row_number() OVER (
                   PARTITION BY lf.cell_id
                   ORDER BY (lf.measured IS NOT FALSE) DESC,
                            CASE lf.class
                                WHEN 'VeryHigh' THEN 4
                                WHEN 'High'     THEN 3
                                WHEN 'Moderate' THEN 2
                                WHEN 'Low'      THEN 1
                                ELSE 0
                            END DESC,
                            lf.score DESC,
                            lf.hazard_type::text
               ) AS rn
        FROM latest_forecast lf
        JOIN cells c ON c.id = lf.cell_id
        WHERE lf.horizon_h = $4
          AND ($5::text IS NULL OR lf.hazard_type::text = $5::text)
    ),
    mvt AS (
        SELECT ST_AsMVTGeom(ST_Transform(p.geom, 3857), bounds.b) AS geom,
               p.cell_id,
               p.score       AS risk_score,
               p.class       AS risk_level,
               p.class       AS worst_level,
               p.hazard      AS worst_hazard,
               p.measured    AS measured,
               p.target_at::text AS target_at
        FROM per_cella p, bounds
        WHERE p.rn = 1
    )
    SELECT ST_AsMVT(mvt.*, 'public.v_forecast_tiles', 4096, 'geom' ORDER BY mvt.cell_id)
    FROM mvt
    $q$
    INTO out
    USING z, x, y, p_horizon, p_hazard;
    RETURN out;
END $function$;

COMMENT ON FUNCTION public.forecast_at(integer, integer, integer, integer, text) IS
    'Tile della previsione per cella a un orizzonte (24/48/72 h), da latest_forecast. '
    'p_hazard NULL = il peggiore fra i pericoli previsti, misurati prima. Celle >= Moderato '
    'e celle non misurate (measured = false, grigie).';
