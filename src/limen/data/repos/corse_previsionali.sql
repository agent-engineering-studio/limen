-- Le corse della previsione per cella che guardano una finestra, con le
-- righe che hanno scritto per un pericolo (`carico_repo.forecast_runs`,
-- `limen production-check`, #891).
--
-- $1 pericolo
-- $2 dal, $3 al: la finestra dei giorni-obiettivo; una corsa la guarda se
--    parte fino a 80 ore prima (`carico.sql`)
-- $4 job: `JOB_FORECAST_HISTORY`
-- $5 caine_norm, $6 soil_factor: i valori neutri della pioggia e del suolo
--    (NULL = il pericolo non ha la regola: nessuna riga neutra)
--
-- Una riga «neutra» è quella di una corsa senza pioggia che si crede
-- misurata: `measured` NULL (= misurato) con la pioggia e il suolo ai loro
-- neutri. Il 4/12/2026 alle 08:20 UTC, con Open-Meteo spento, la corsa ne ha
-- scritte 321 288 sulla sola suscettibilità. Il filtro su `computed_at` tiene
-- la lettura dentro le partizioni del giorno.
SELECT jr.id,
       jr.started_at,
       jr.finished_at,
       jr.status,
       count(ra.cell_id)::int AS righe,
       (count(ra.cell_id) FILTER (
            WHERE $5::float8 IS NOT NULL
              AND ra.measured IS NULL
              AND coalesce((ra.factors -> 'meteo_terms' ->> 'caine_norm')::float8, $5) = $5
              AND coalesce((ra.factors -> 'meteo_terms' ->> 'soil_factor')::float8, $6) = $6
       ))::int AS neutre
FROM job_runs jr
LEFT JOIN risk_assessments ra
       ON ra.hazard_type = $1::hazard_type
      AND ra.horizon LIKE '+%'
      AND ra.computed_at >= jr.started_at
      AND ra.computed_at <= coalesce(jr.finished_at, $3::timestamptz)
      -- Limiti costanti: il planner sfoltisce le partizioni prima di cominciare.
      AND ra.computed_at >= $2::timestamptz - interval '80 hours'
      AND ra.computed_at <= $3::timestamptz + interval '6 hours'
WHERE jr.job_id = $4::text
  AND jr.scope IS NULL
  AND jr.started_at >= $2::timestamptz - interval '80 hours'
  AND jr.started_at <= $3::timestamptz
GROUP BY jr.id, jr.started_at, jr.finished_at, jr.status
ORDER BY jr.started_at
