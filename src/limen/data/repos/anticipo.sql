-- Quanto prima Limen ha visto un evento: un oggetto JSON (`anticipo_repo.misura`,
-- `limen lead-time`).
--
-- $1 istat:    i codici ISTAT dei comuni dell'evento
-- $2 hazard:   landslide | flood | wildfire
-- $3 event_at: quando è successo
-- $4 tol:      ore di tolleranza attorno all'evento per dire «la previsione
--              puntava lì» (12 = la stessa mezza giornata)
-- $5 job:      l'id del job orario in `job_runs` (`JOB_HOURLY_MONITORING`)
-- $6 prev:     l'id del job della previsione per cella (`JOB_FORECAST_HISTORY`)
-- $7 escluse:  id di `job_runs` delle corse previsionali da non contare (la
--              verifica di produzione, #978: le stesse tolte dal carico)
--
-- Ogni filtro su risk_assessments porta computed_at: è partizionata per
-- giorno, e senza la finestra la query attraversa tutte le partizioni (su
-- questo disco: minuti invece di secondi).
WITH ev AS (
    SELECT $3::timestamptz AS t, make_interval(hours => $4::int) AS tol
),
escluse AS (
    SELECT x.started_at AS dal, coalesce(x.finished_at, ev.t) AS al
    FROM job_runs x, ev
    WHERE x.id = ANY (coalesce($7::bigint[], ARRAY[]::bigint[]))
),
celle AS (
    SELECT DISTINCT cell_id FROM cell_comune_tutte
    WHERE istat_code = ANY ($1::text[])
),
-- Le corse previsionali (+24/+48/+72 h) il cui momento-obiettivo cade
-- nell'intorno dell'evento. Lo storico tiene solo le celle ≥ Moderato:
-- nessuna riga = previsto sotto Moderato, non «non calcolato». Una riga non
-- misurata (senza pioggia, #345) non è una previsione: resta fuori dalle
-- corse, e se è l'unica cosa che c'era la previsione è «non valutata»
-- (`previsione_valutata`), non «sotto Moderato».
tutte_previste AS (
    SELECT ra.computed_at AS run_at,
           ltrim(rtrim(ra.horizon, 'h'), '+')::int AS horizon_h,
           ra.cell_id, ra.score, ra.class, ra.factors, ra.measured IS NOT FALSE AS misurata
    FROM risk_assessments ra, ev
    WHERE ra.hazard_type = $2::hazard_type
      AND ra.horizon LIKE '+%'
      AND ra.computed_at BETWEEN ev.t - interval '80 hours' - ev.tol AND ev.t
      AND ra.cell_id IN (SELECT cell_id FROM celle)
      AND ra.computed_at + make_interval(hours => ltrim(rtrim(ra.horizon, 'h'), '+')::int)
          BETWEEN ev.t - ev.tol AND ev.t + ev.tol
      AND NOT EXISTS (SELECT 1 FROM escluse e WHERE ra.computed_at BETWEEN e.dal AND e.al)
),
previste AS (
    SELECT run_at, horizon_h, cell_id, score, class, factors
    FROM tutte_previste WHERE misurata
),
corse AS (
    SELECT DISTINCT ON (run_at, horizon_h)
           run_at, horizon_h, score, class, factors, cell_id,
           count(*) OVER (PARTITION BY run_at, horizon_h) AS celle_sopra_soglia
    FROM previste
    ORDER BY run_at, horizon_h, score DESC
),
-- Lo sweep orario (horizon '24h'): cosa diceva Limen «adesso» prima e
-- durante l'evento. Scrittura sparsa (#135): una riga solo a cambio classe.
osservate AS (
    SELECT ra.computed_at, ra.cell_id, ra.score, ra.class, ra.measured, ra.factors
    FROM risk_assessments ra, ev
    WHERE ra.hazard_type = $2::hazard_type
      AND ra.horizon = '24h'
      AND ra.computed_at BETWEEN ev.t - interval '72 hours' AND ev.t + interval '6 hours'
      AND ra.cell_id IN (SELECT cell_id FROM celle)
),
-- La classe di fondo del comune, da 10 a 4 giorni prima: dove il terreno
-- tiene una cella in Moderato tutti i giorni, una previsione Moderata non è
-- un segnale, è lo sfondo.
fondo AS (
    SELECT ra.computed_at, ra.class, ra.score
    FROM risk_assessments ra, ev
    WHERE ra.hazard_type = $2::hazard_type
      AND ra.horizon = '24h'
      AND ra.computed_at BETWEEN ev.t - interval '10 days' AND ev.t - interval '4 days'
      AND ra.cell_id IN (SELECT cell_id FROM celle)
),
-- Quando il pericolo ha girato sulla regione dell'evento, nei dieci giorni
-- prima: dice se c'era una valutazione nelle ore prima (`pericolo_valutato`)
-- e nella finestra del fondo (`fondo_valutato`). Si guarda la regione, non
-- l'Italia: lo sweep valuta le regioni una per una, e una che fallisce non è
-- coperta dalle altre. E non solo le righe delle celle: uno sweep calmo non
-- ne scrive (#135), e il comune tranquillo sembrerebbe non valutato. Basta
-- una corsa riuscita della sua regione, o una riga delle sue celle.
valutato AS (
    SELECT jr.started_at AS t
    FROM job_runs jr, ev
    WHERE jr.job_id = $5::text
      AND jr.status = 'ok'
      AND jr.metrics->>'hazard' = $2::text
      AND jr.scope IN (SELECT DISTINCT g.aoi_id FROM grid_cells g
                       WHERE g.id IN (SELECT cell_id FROM celle))
      AND jr.started_at BETWEEN ev.t - interval '10 days' AND ev.t
    UNION ALL
    SELECT ra.computed_at
    FROM risk_assessments ra, ev
    WHERE ra.hazard_type = $2::hazard_type
      AND ra.cell_id IN (SELECT cell_id FROM celle)
      AND ra.computed_at BETWEEN ev.t - interval '10 days' AND ev.t
),
ordine(class, rango) AS (
    VALUES ('None', 0), ('Low', 1), ('Moderate', 2), ('High', 3), ('VeryHigh', 4)
)
SELECT json_build_object(
    'evento', (SELECT t FROM ev),
    'celle', (SELECT count(*) FROM celle),
    -- Oltre la retention (ASSESSMENTS_RETENTION_DAYS, 30 giorni) lo storico
    -- non c'è più: «nessuna riga» lì vuol dire «non verificabile».
    'storico_dal', (SELECT min(computed_at) FROM risk_assessments
                    WHERE hazard_type = $2::hazard_type AND horizon = '+24h'),
    -- La retention cancella per partizione (un giorno UTC): la più vecchia
    -- rimasta dice da quando c'è ancora tutto, righe del fondo comprese. Le
    -- righe `+24h` no: si scrivono solo da Moderato in su, e la loro assenza
    -- è un fondo basso, non uno storico cancellato.
    -- Solo le partizioni con righe (`reltuples > 0`, le statistiche): quelle
    -- vuote le crea in anticipo `ensure_partitions`, e su questo server lo
    -- storico comincia il 6/11/2026 con le partizioni dal 4/11 — contarle
    -- faceva passare per completo un fondo di due giorni più corto. Una
    -- partizione mai analizzata (-1) non conta: l'errore è verso il «non
    -- verificabile», mai verso un fondo inventato. Nessuna partizione con
    -- statistiche (un'installazione nuova prima del primo ANALYZE) vale
    -- «da oggi»: NULL l'esito lo leggerebbe come una misura vecchia, senza
    -- il controllo.
    'partizioni_dal', coalesce(
                        (SELECT min(to_date(right(c.relname, 8), 'YYYYMMDD'))
                         FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                         WHERE i.inhparent = 'public.risk_assessments'::regclass
                           AND c.relname ~ '^risk_assessments_[0-9]{8}$'
                           AND c.reltuples > 0),
                        (now() AT TIME ZONE 'UTC')::date),
    'anticipo_ore_moderato', (
        SELECT round(extract(epoch FROM (SELECT t FROM ev) - min(run_at)) / 3600)
        FROM corse),
    'anticipo_ore_alto', (
        SELECT round(extract(epoch FROM (SELECT t FROM ev) - min(run_at)) / 3600)
        FROM corse WHERE class IN ('High', 'VeryHigh')),
    'classe_prevista_max', (
        SELECT c.class FROM corse c JOIN ordine o USING (class)
        ORDER BY o.rango DESC, c.score DESC LIMIT 1),
    'fondo_classe_max', (
        SELECT f.class FROM fondo f JOIN ordine o USING (class)
        ORDER BY o.rango DESC, f.score DESC LIMIT 1),
    'fondo_giorni_moderato', (
        SELECT count(DISTINCT computed_at::date) FROM fondo
        WHERE class IN ('Moderate', 'High', 'VeryHigh')),
    'corse', COALESCE((
        SELECT json_agg(json_build_object(
                   'run_at', run_at, 'horizon_h', horizon_h,
                   'target_at', run_at + make_interval(hours => horizon_h),
                   'classe', class, 'score', round(score::numeric, 3),
                   'celle_sopra_soglia', celle_sopra_soglia,
                   'cella', cell_id, 'fattori', factors)
               ORDER BY run_at)
        FROM corse), '[]'::json),
    'adesso_primo_moderato', (
        SELECT min(computed_at) FROM osservate
        WHERE class IN ('Moderate', 'High', 'VeryHigh')),
    'adesso_classe_max', (
        SELECT o.class FROM osservate o JOIN ordine r USING (class)
        WHERE o.computed_at <= (SELECT t FROM ev)
        ORDER BY r.rango DESC, o.score DESC LIMIT 1),
    -- Lo storico più vecchio (`storico_dal`) non dice se il pericolo ha
    -- girato: un job fermo da tre giorni lascia l'evento senza valutazione, e
    -- «non valutato» non è «mancato».
    'pericolo_valutato', EXISTS (
        SELECT 1 FROM valutato, ev WHERE valutato.t BETWEEN ev.t - interval '80 hours' AND ev.t),
    -- Le corse previsionali vuote dicono «sotto Moderato» solo se una corsa
    -- riuscita puntava davvero all'evento: con il worker fermo dal 13 al
    -- 19/11/2026 cinque eventi risultavano mancati senza che nessuna
    -- previsione li avesse guardati. Gli orizzonti sono quelli di `carico.sql`,
    -- e la corsa conta per questo pericolo solo se il pericolo è riuscito:
    -- la stessa regola di `carico.sql` sulle righe con `scope` (#345).
    'previsione_valutata', EXISTS (
        SELECT 1 FROM job_runs jr, ev, unnest(ARRAY[24, 48, 72]) AS h
        WHERE jr.job_id = $6::text
          AND jr.status = 'ok'
          AND (jr.scope = $2::text OR (jr.scope IS NULL AND NOT EXISTS (
                SELECT 1 FROM job_runs p
                WHERE p.job_id = jr.job_id
                  AND p.scope IS NOT NULL
                  AND p.started_at BETWEEN jr.started_at
                                       AND coalesce(jr.finished_at, ev.t))))
          AND jr.started_at BETWEEN ev.t - interval '80 hours' - ev.tol AND ev.t
          AND jr.started_at + make_interval(hours => h)
              BETWEEN ev.t - ev.tol AND ev.t + ev.tol
          AND NOT EXISTS (SELECT 1 FROM escluse e WHERE jr.started_at BETWEEN e.dal AND e.al))
        AND NOT (EXISTS (SELECT 1 FROM tutte_previste WHERE NOT misurata)
                 AND NOT EXISTS (SELECT 1 FROM previste)),
    -- Né le partizioni (`partizioni_dal`) dicono se il fondo è stato misurato:
    -- sono di tutti i pericoli. Un pericolo acceso due giorni prima non ha
    -- fondo, e un fondo mai misurato si leggerebbe come un fondo basso.
    'fondo_valutato', EXISTS (
        SELECT 1 FROM valutato, ev
        WHERE valutato.t BETWEEN ev.t - interval '10 days' AND ev.t - interval '4 days'),
    -- Solo le ore prima dell'evento: un dato tornato dopo non dice niente su
    -- quello che Limen vedeva prima.
    'adesso_misurato', (
        SELECT count(*) FROM osservate
        WHERE measured IS NOT FALSE AND computed_at <= (SELECT t FROM ev)),
    'adesso_non_misurato', (
        SELECT count(*) FROM osservate
        WHERE measured IS FALSE AND computed_at <= (SELECT t FROM ev)),
    'adesso_picco', (
        SELECT json_build_object('t', computed_at, 'classe', class,
                                 'score', round(score::numeric, 3),
                                 'cella', cell_id, 'fattori', factors)
        FROM osservate WHERE computed_at <= (SELECT t FROM ev)
        ORDER BY (measured IS NOT FALSE) DESC, score DESC LIMIT 1),
    -- Gli alert davvero spediti: uno per cella, quindi riassunti.
    'allerte', (
        SELECT json_build_object('prima', min(dispatched_at),
                                 'celle', count(DISTINCT COALESCE(ad.cell_id, ad.istat_code)),
                                 'livelli', array_agg(DISTINCT level))
        FROM alert_dispatches ad, ev
        WHERE ad.hazard_type = $2::hazard_type
          AND (ad.cell_id IN (SELECT cell_id FROM celle) OR ad.istat_code = ANY ($1::text[]))
          AND ad.dispatched_at BETWEEN ev.t - interval '72 hours' AND ev.t + interval '6 hours'
        HAVING count(*) > 0)
)
