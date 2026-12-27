-- Migration 140 — `v_comune_tiles` dice quali pericoli non sono misurati (#1066).
--
-- La vista tiene una riga per comune, quella del pericolo peggiore fra i
-- **misurati**, e `measured` è vero se almeno uno lo è. Con le frane non
-- misurate e gli incendi calmi il comune usciva «calmo»: un buco letto come
-- una buona notizia. La colonna nuova elenca i pericoli senza misura, e il
-- colore lo decide la mappa, che sa quale pericolo si sta guardando.
--
-- Colonna in coda: `CREATE OR REPLACE` conserva i permessi di `limen_tiles`
-- (078) e le colonne di prima restano identiche. Nessun dato si riscrive.

CREATE OR REPLACE VIEW v_comune_tiles AS
WITH ordinati AS (
    SELECT m.*,
           row_number() OVER (
               PARTITION BY m.istat_code
               ORDER BY CASE WHEN m.measured THEN 0 ELSE 1 END,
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
           max(m.priority) FILTER (WHERE m.measured)
               OVER (PARTITION BY m.istat_code) AS attention,
           bool_or(m.measured) OVER (PARTITION BY m.istat_code) AS any_measured,
           string_agg(m.hazard_type::text, ',') FILTER (WHERE NOT m.measured)
               OVER (PARTITION BY m.istat_code) AS non_misurati
    FROM mv_comune_risk m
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
