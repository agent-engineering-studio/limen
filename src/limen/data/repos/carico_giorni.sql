-- Il carico giorno per giorno e orizzonte per orizzonte, per un pericolo
-- (`carico_repo.per_giorno`, #978). Le stesse regole di `carico.sql` — riga
-- non misurata che non conta, giorno tutto cieco fuori dal denominatore,
-- corse escluse tolte prima di aggregare, giorni valutati solo se una corsa
-- riuscita li ha guardati, giorno civile italiano dell'obiettivo — ma senza
-- sommare: una riga per (orizzonte, giorno valutato) con i comuni sopra
-- Moderato. Così il controllo di produzione ricava da una lettura sola il
-- carico di qualunque insieme di giorni (finestra ufficiale, finestra breve,
-- giorni civili interi, le stesse date con e senza una corsa).
--
-- `orizzonte` 0 è l'unione (una corsa qualunque, come il lordo di
-- `carico.sql`); 24, 48 e 72 sono i singoli orizzonti di
-- `limen-forecast-history`, ciascuno con i giorni che lui ha guardato.
--
-- $1 dal, $2 al: la finestra (NULL = da sempre / adesso)
-- $3 job:        l'id del job della previsione per cella
-- $4 escluse:    id di `job_runs` delle corse da togliere
-- $5 pericolo
WITH finestra AS (
    SELECT $1::timestamptz AS dal, coalesce($2::timestamptz, now()) AS al
),
escluse AS (
    SELECT x.started_at AS dal, coalesce(x.finished_at, f.al) AS al
    FROM job_runs x CROSS JOIN finestra f
    WHERE x.id = ANY(coalesce($4::bigint[], ARRAY[]::bigint[]))
),
righe AS (
    SELECT DISTINCT
           cc.istat_code,
           ltrim(rtrim(ra.horizon, 'h'), '+')::int AS orizzonte,
           ra.measured IS NOT FALSE AS misurata,
           ((ra.computed_at
             + make_interval(hours => ltrim(rtrim(ra.horizon, 'h'), '+')::int))
            AT TIME ZONE 'Europe/Rome')::date AS giorno
    FROM risk_assessments ra
    JOIN cell_comune_tutte cc ON cc.cell_id = ra.cell_id
    CROSS JOIN finestra f
    WHERE ra.hazard_type = $5::hazard_type
      AND ra.horizon LIKE '+%'
      AND ra.class IN ('Moderate', 'High', 'VeryHigh')
      AND ra.computed_at <= f.al
      AND (f.dal IS NULL OR ra.computed_at >= f.dal - interval '80 hours')
      AND NOT EXISTS (SELECT 1 FROM escluse e WHERE ra.computed_at BETWEEN e.dal AND e.al)
),
righe_o AS (
    SELECT istat_code, orizzonte, misurata, giorno FROM righe
    UNION ALL
    SELECT istat_code, 0, misurata, giorno FROM righe
),
sopra AS (
    SELECT DISTINCT istat_code, orizzonte, giorno FROM righe_o WHERE misurata
),
ciechi AS (
    SELECT orizzonte, giorno FROM righe_o GROUP BY orizzonte, giorno HAVING NOT bool_or(misurata)
),
-- Come in `carico.sql`: la riga per pericolo della corsa, o quella della
-- corsa intera per lo storico scritto prima delle righe per pericolo.
corse AS (
    SELECT jr.started_at
    FROM job_runs jr
    CROSS JOIN finestra f
    WHERE jr.job_id = $3::text
      AND jr.status = 'ok'
      AND (jr.scope IS NULL OR jr.scope = $5::text)
      AND EXISTS (SELECT 1 FROM hazards h WHERE h.hazard = $5::hazard_type AND h.enabled)
      AND jr.started_at <= f.al
      AND (f.dal IS NULL OR jr.started_at >= f.dal - interval '80 hours')
      AND NOT EXISTS (SELECT 1 FROM escluse e WHERE jr.started_at BETWEEN e.dal AND e.al)
      AND (jr.scope IS NOT NULL OR NOT EXISTS (
            SELECT 1 FROM job_runs p
            WHERE p.job_id = jr.job_id
              AND p.scope IS NOT NULL
              AND p.started_at BETWEEN jr.started_at AND coalesce(jr.finished_at, f.al)))
),
giorni_job AS (
    SELECT DISTINCT
           h AS orizzonte,
           ((c.started_at + make_interval(hours => h)) AT TIME ZONE 'Europe/Rome')::date AS giorno
    FROM corse c
    CROSS JOIN unnest(ARRAY[24, 48, 72]) AS h
),
giorni AS (
    (SELECT orizzonte, giorno FROM giorni_job
     UNION
     SELECT 0, giorno FROM giorni_job
     UNION
     SELECT orizzonte, giorno FROM sopra)
    EXCEPT
    SELECT orizzonte, giorno FROM ciechi
),
nella_finestra AS (
    SELECT g.orizzonte, g.giorno
    FROM giorni g CROSS JOIN finestra f
    WHERE g.giorno <= (f.al AT TIME ZONE 'Europe/Rome')::date
      AND (f.dal IS NULL OR g.giorno >= (f.dal AT TIME ZONE 'Europe/Rome')::date)
)
SELECT n.orizzonte, n.giorno, count(s.istat_code)::int AS sopra
FROM nella_finestra n
LEFT JOIN sopra s USING (orizzonte, giorno)
GROUP BY n.orizzonte, n.giorno
ORDER BY n.orizzonte, n.giorno
