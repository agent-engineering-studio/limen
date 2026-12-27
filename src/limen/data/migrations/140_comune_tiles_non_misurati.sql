-- Migration 140 — le tile dicono quali pericoli non sono misurati (#1066).
--
-- La vista tiene una riga per comune, quella del pericolo peggiore fra i
-- **misurati**, e `measured` è vero se almeno uno lo è. Con le frane non
-- misurate e gli incendi calmi il comune usciva «calmo»: un buco letto come
-- una buona notizia. La colonna nuova elenca i pericoli senza misura, e il
-- colore lo decide la mappa, che sa quale pericolo si sta guardando.
--
-- Lo stesso vale per le celle della vista d'insieme (`multi_hazard_at`), che
-- stanno sopra i comuni e ne coprirebbero il grigio, e per le regioni, che non
-- esponevano `measured`. `forecast_at` non cambia: porta già ogni cella non
-- misurata, e le altre sono almeno Moderate.
--
-- Colonne in coda: `CREATE OR REPLACE` conserva i permessi di `limen_tiles`
-- (078) e le colonne di prima restano identiche. Nessun dato si riscrive.

CREATE OR REPLACE VIEW v_comune_tiles AS
WITH base AS (
    -- Senza nemmeno una cella calcolata `m.measured` è vero (067: il LEFT JOIN
    -- a vuoto dà NULL, letto «misurato»): mai calcolato è un buco come gli altri.
    SELECT m.*, m.measured AND m.n_cells > 0 AS misurato
    FROM mv_comune_risk m
),
ordinati AS (
    SELECT m.*,
           row_number() OVER (
               PARTITION BY m.istat_code
               ORDER BY CASE WHEN m.misurato THEN 0 ELSE 1 END,
                        CASE m.worst_class
                            WHEN 'VeryHigh' THEN 4
                            WHEN 'High'     THEN 3
                            WHEN 'Moderate' THEN 2
                            WHEN 'Low'      THEN 1
                            ELSE 0
                        END DESC,
                        m.max_score DESC NULLS LAST,
                        m.hazard_type::text
           ) AS rn,
           max(m.priority) FILTER (WHERE m.misurato)
               OVER (PARTITION BY m.istat_code) AS attention,
           bool_or(m.misurato) OVER (PARTITION BY m.istat_code) AS any_measured,
           string_agg(m.hazard_type::text, ',') FILTER (WHERE NOT m.misurato)
               OVER (
                   PARTITION BY m.istat_code
                   ORDER BY m.hazard_type::text
                   ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
               ) AS non_misurati
    FROM base m
)
SELECT istat_code,
       name,
       aoi_id,
       hazard_type AS worst_hazard,
       worst_class,
       max_score,
       round(attention::numeric, 3)::double precision AS attention,
       any_measured AS measured,
       n_cells,
       n_alert,
       geom,
       centroid,
       COALESCE(non_misurati, '') AS unmeasured_hazards
FROM ordinati
WHERE rn = 1;

COMMENT ON VIEW v_comune_tiles IS
    'Una riga per comune: classe del pericolo peggiore *misurato*, quale, e '
    'il numero di attenzione (massimo delle priorità misurate). `measured` '
    'falso e `attention` NULL quando nessun pericolo ha ricevuto il suo '
    'segnale dinamico. `unmeasured_hazards` elenca, separati da virgola, i '
    'pericoli senza misura (vuoto = tutti misurati): un comune calmo con un '
    'pericolo in elenco va disegnato in grigio.';

-- Le celle di tutti i pericoli insieme: come 054, con `unmeasured_hazards`.
-- `SECURITY DEFINER SET search_path` si ripete: il `REPLACE` azzera la 078.
CREATE OR REPLACE FUNCTION public.multi_hazard_at(z integer, x integer, y integer)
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
    -- Il confronto avviene in 4326, cioè nel sistema in cui le geometrie
    -- sono memorizzate e in cui esiste l'indice GIST: trasformare la colonna
    -- (`ST_Transform(g.geom, 3857) && ...`) rende l'espressione non
    -- indicizzabile e obbliga a leggere tutte le 312.550 celle per ogni
    -- tile. Misurato: 1,5 s contro i ~100 ms della vista delle frane, che
    -- pg_tileserv interroga proprio così. Si trasforma il riquadro, che è
    -- una geometria sola.
    WHERE g.geom && ST_Transform(bounds.b, 4326)
),
accesi AS (
    SELECT hazard FROM hazards WHERE enabled
),
per_cella AS (
    SELECT lr.cell_id,
           lr.hazard_type,
           lr.score,
           lr.class,
           COALESCE(lr.measured, true) AS measured,
           row_number() OVER (
               PARTITION BY lr.cell_id
               ORDER BY CASE WHEN COALESCE(lr.measured, true) THEN 0 ELSE 1 END,
                        CASE lr.class
                            WHEN 'VeryHigh' THEN 4
                            WHEN 'High'     THEN 3
                            WHEN 'Moderate' THEN 2
                            WHEN 'Low'      THEN 1
                            ELSE 0
                        END DESC,
                        lr.score DESC NULLS LAST,
                        -- Spareggio sul nome: senza, due pericoli a pari
                        -- classe e pari punteggio si alternerebbero fra una
                        -- tile e l'altra e la mappa sembrerebbe cambiare
                        -- senza motivo.
                        lr.hazard_type::text
           ) AS rn,
           count(*) FILTER (WHERE lr.class IS NOT NULL)
               OVER (PARTITION BY lr.cell_id) AS hazards_scored,
           -- L'ordine deterministico lo dà la finestra, non l'aggregato:
           -- `array_agg(... ORDER BY ...) OVER (...)` non è ammesso, e senza
           -- un ordine l'elenco dei pericoli cambierebbe fra una tile e
           -- l'altra.
           array_agg(lr.hazard_type::text)
               FILTER (WHERE lr.class IN ('High', 'VeryHigh'))
               OVER (
                   PARTITION BY lr.cell_id
                   ORDER BY lr.hazard_type::text
                   ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
               ) AS hazards_at_high,
           array_agg(lr.hazard_type)
               FILTER (WHERE COALESCE(lr.measured, true) AND lr.class IS NOT NULL)
               OVER (PARTITION BY lr.cell_id) AS misurati
    FROM latest_risk lr
    JOIN cells c ON c.id = lr.cell_id
),
mvt AS (
    SELECT ST_AsMVTGeom(ST_Transform(c.geom, 3857), bounds.b) AS geom,
           p.cell_id,
           p.hazard_type::text AS worst_hazard,
           p.class             AS worst_level,
           p.score             AS worst_score,
           p.measured,
           p.hazards_scored,
           array_to_string(p.hazards_at_high, ',') AS hazards_at_high,
           -- Anche un pericolo acceso ma mai calcolato sulla cella è un buco.
           array_to_string(ARRAY(
               SELECT a.hazard::text FROM accesi a
               WHERE NOT a.hazard = ANY (COALESCE(p.misurati, '{}'))
               ORDER BY a.hazard::text
           ), ',') AS unmeasured_hazards
    FROM per_cella p
    JOIN cells c ON c.id = p.cell_id, bounds
    WHERE p.rn = 1 AND p.class IS NOT NULL
)
SELECT ST_AsMVT(mvt.*, 'public.v_multi_hazard', 4096, 'geom' ORDER BY mvt.cell_id)
FROM mvt;
$function$;

-- Le regioni: come 105, con `measured` (falso se nessuna cella ha la misura
-- delle frane, che è il pericolo di questa vista).
CREATE OR REPLACE VIEW v_region_tiles AS
 WITH per_regione AS (
         SELECT m.aoi_id,
            count(m.cell_id) AS cells,
            count(*) FILTER (WHERE m.risk_level = 'Moderate'::text) AS moderate,
            count(*) FILTER (WHERE m.risk_level = ANY (ARRAY['High'::text, 'VeryHigh'::text])) AS high_or_above,
            max(m.risk_score) AS max_score,
            (array_agg(m.risk_level ORDER BY m.risk_score DESC NULLS LAST))[1] AS risk_level,
            bool_or(COALESCE(m.measured, true)) AS measured
           FROM mv_latest_risk m
          WHERE m.hazard_type = 'landslide'::hazard_type AND m.risk_score IS NOT NULL
          GROUP BY m.aoi_id
        )
 SELECT a.id AS aoi_id,
    a.name,
    COALESCE(r.cells, 0::bigint) AS cells,
    COALESCE(r.moderate, 0::bigint) AS moderate,
    COALESCE(r.high_or_above, 0::bigint) AS high_or_above,
    r.max_score,
    COALESCE(r.risk_level, 'None'::text) AS risk_level,
    a.geom,
    COALESCE(r.measured, false) AS measured
   FROM aoi a
     LEFT JOIN per_regione r ON r.aoi_id = a.id;
