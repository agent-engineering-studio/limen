-- Il carico: su quanti comuni-giorno Limen ha previsto ≥ Moderato, pericolo
-- per pericolo (`carico_repo.misura`, `limen verifiche-report`, #345). È il
-- numero che va letto accanto alla quota di eventi colti: prevedere Moderato
-- ovunque coglie tutto.
--
-- $1 dal:  inizio della finestra (NULL = da quando c'è lo storico)
-- $2 al:   fine della finestra (NULL = adesso)
-- $3 job:  l'id del job della previsione per cella (`JOB_FORECAST_HISTORY`)
--
-- Stessa definizione dell'evento colto (`anticipo.sql`): una corsa
-- previsionale che punta a quel giorno, su una cella del comune. Lo storico
-- tiene le righe previsionali solo da Moderato in su, quindi contarle è
-- contare i comuni-giorno sopra soglia. Il giorno è quello UTC del
-- momento-obiettivo, come le partizioni. Il carico è lordo: lo sfondo di un
-- comune che sta in Moderato tutti i giorni conta, perché è quello che la
-- mappa mostra.
--
-- Una riga non misurata (`measured` falso: per le frane, la pioggia non
-- arrivata) non conta: è la predisposizione statica, non una previsione
-- (#345). E un giorno le cui righe sono **tutte** non misurate esce anche
-- dal denominatore: lasciarlo lì lo farebbe passare per calmo (4/12/2026,
-- Open-Meteo spento, corse `ok` col 34 % delle celle a Moderato sulla sola
-- S). Se un'altra corsa misurata quel giorno stava tutta sotto Moderato, il
-- giorno esce lo stesso: l'errore va verso un carico più alto, mai più basso.
--
-- Accanto al carico lordo — una corsa qualunque, a +24, +48 o +72 h — c'è
-- quello del solo orizzonte +24 h, che come il backtest guarda il giorno
-- con la previsione più vicina e non l'unione di dodici corse. Ha i suoi
-- giorni: quelli che una corsa ha guardato a +24 h.
--
-- Ogni filtro su risk_assessments porta computed_at (partizioni per giorno):
-- una corsa parte al più 72 ore prima del suo obiettivo, da cui le 80 ore.
WITH finestra AS (
    SELECT $1::timestamptz AS dal, coalesce($2::timestamptz, now()) AS al
),
righe AS (
    SELECT DISTINCT
           ra.hazard_type AS hazard,
           cc.istat_code,
           ra.horizon = '+24h' AS a_24h,
           ra.measured IS NOT FALSE AS misurata,
           ((ra.computed_at
             + make_interval(hours => ltrim(rtrim(ra.horizon, 'h'), '+')::int))
            AT TIME ZONE 'UTC')::date AS giorno
    FROM risk_assessments ra
    JOIN cell_comune_tutte cc ON cc.cell_id = ra.cell_id
    CROSS JOIN finestra f
    WHERE ra.horizon LIKE '+%'
      AND ra.class IN ('Moderate', 'High', 'VeryHigh')
      AND ra.computed_at <= f.al
      AND (f.dal IS NULL OR ra.computed_at >= f.dal - interval '80 hours')
),
sopra AS (
    SELECT hazard, istat_code, a_24h, giorno FROM righe WHERE misurata
),
ciechi AS (
    SELECT hazard, giorno FROM righe GROUP BY hazard, giorno HAVING NOT bool_or(misurata)
),
ciechi_24h AS (
    SELECT hazard, giorno FROM righe WHERE a_24h
    GROUP BY hazard, giorno HAVING NOT bool_or(misurata)
),
-- I giorni-obiettivo che una corsa riuscita ha davvero guardato: senza, un
-- giorno in cui la previsione non ha girato conterebbe come un giorno calmo
-- e abbasserebbe il carico. Gli orizzonti sono quelli di
-- `limen-forecast-history` (+24/+48/+72 h). La riga di `job_runs` è una per
-- corsa, non per pericolo: un pericolo fallito dentro una corsa riuscita qui
-- non si vede, e i suoi giorni contano come valutati.
giorni_job AS (
    SELECT DISTINCT
           h = 24 AS a_24h,
           ((jr.started_at + make_interval(hours => h)) AT TIME ZONE 'UTC')::date AS giorno
    FROM job_runs jr
    CROSS JOIN unnest(ARRAY[24, 48, 72]) AS h
    CROSS JOIN finestra f
    WHERE jr.job_id = $3::text
      AND jr.status = 'ok'
      AND jr.started_at <= f.al
      AND (f.dal IS NULL OR jr.started_at >= f.dal - interval '80 hours')
),
giorni AS (
    (SELECT h.hazard, g.giorno
     FROM hazards h CROSS JOIN giorni_job g
     WHERE h.enabled
     UNION
     SELECT hazard, giorno FROM sopra)
    EXCEPT
    SELECT hazard, giorno FROM ciechi
),
giorni_24h AS (
    (SELECT h.hazard, g.giorno
     FROM hazards h CROSS JOIN giorni_job g
     WHERE h.enabled AND g.a_24h
     UNION
     SELECT hazard, giorno FROM sopra WHERE a_24h)
    EXCEPT
    SELECT hazard, giorno FROM ciechi_24h
),
-- Solo i giorni dentro la finestra, e mai il futuro: un obiettivo di domani
-- non è ancora un giorno in cui un evento poteva essere colto.
nella_finestra AS (
    SELECT g.hazard, g.giorno
    FROM giorni g CROSS JOIN finestra f
    WHERE g.giorno <= (f.al AT TIME ZONE 'UTC')::date
      AND (f.dal IS NULL OR g.giorno >= (f.dal AT TIME ZONE 'UTC')::date)
),
nella_finestra_24h AS (
    SELECT g.hazard, g.giorno
    FROM giorni_24h g CROSS JOIN finestra f
    WHERE g.giorno <= (f.al AT TIME ZONE 'UTC')::date
      AND (f.dal IS NULL OR g.giorno >= (f.dal AT TIME ZONE 'UTC')::date)
)
SELECT n.hazard::text AS hazard,
       count(*)::int AS giorni,
       min(n.giorno) AS dal_giorno,
       max(n.giorno) AS al_giorno,
       (SELECT count(DISTINCT istat_code) FROM cell_comune_tutte)::int AS comuni,
       (SELECT count(DISTINCT (s.istat_code, s.giorno))
        FROM sopra s JOIN nella_finestra x USING (hazard, giorno)
        WHERE s.hazard = n.hazard)::int AS comuni_giorno_sopra,
       (SELECT count(*) FROM nella_finestra_24h x WHERE x.hazard = n.hazard)::int AS giorni_24h,
       (SELECT count(DISTINCT (s.istat_code, s.giorno))
        FROM sopra s JOIN nella_finestra_24h x USING (hazard, giorno)
        WHERE s.hazard = n.hazard AND s.a_24h)::int AS comuni_giorno_sopra_24h
FROM nella_finestra n
GROUP BY n.hazard
