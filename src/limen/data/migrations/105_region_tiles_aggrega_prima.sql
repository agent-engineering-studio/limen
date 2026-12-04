-- 105 — v_region_tiles aggrega le celle prima di prendere la geometria.
--
-- La vista di 048 univa `aoi` alle celle e poi raggruppava per (id, name,
-- geom): la geometria della regione (~6,7 KB) viaggiava su ognuna delle
-- 312.550 righe, e l'`array_agg(... ORDER BY risk_score)` le ordinava su
-- disco (~200 MB di file temporanei) a ogni tile. Misurato il 2026-12-04:
-- 3,2 s per tile; alla vista nazionale MapLibre ne chiede sei e più insieme,
-- pg_tileserv va in timeout e risponde 500.
--
-- Qui si aggrega `mv_latest_risk` per `aoi_id` (righe strette) e la geometria
-- si aggiunge alle 20 righe del risultato. Stesse colonne, stessi tipi, stesso
-- ordine, stessi valori: una regione senza celle punteggiate ha ancora
-- cells = moderate = high_or_above = 0, max_score NULL e classe 'None'.

CREATE OR REPLACE VIEW v_region_tiles AS
 WITH per_regione AS (
         SELECT m.aoi_id,
            count(m.cell_id) AS cells,
            count(*) FILTER (WHERE m.risk_level = 'Moderate'::text) AS moderate,
            count(*) FILTER (WHERE m.risk_level = ANY (ARRAY['High'::text, 'VeryHigh'::text])) AS high_or_above,
            max(m.risk_score) AS max_score,
            (array_agg(m.risk_level ORDER BY m.risk_score DESC NULLS LAST))[1] AS risk_level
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
    a.geom
   FROM aoi a
     LEFT JOIN per_regione r ON r.aoi_id = a.id;
