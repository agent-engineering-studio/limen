-- 118 — `rebuild_latest_risk()` porta anche `measured` (#842, invariante di #143).
--
-- La funzione è della 049, la colonna `measured` della 053: ricostruendo
-- `latest_risk` dallo storico copiava tutto tranne il flag, e una cella «non
-- misurata» tornava NULL, cioè misurata. È l'errore nella direzione
-- rassicurante che la 053 esiste per impedire. Nessun job la chiama: la usano
-- i test e il ripristino a mano, che è proprio il momento in cui non si
-- guarda. Stessa funzione, con la colonna in più.

CREATE OR REPLACE FUNCTION rebuild_latest_risk() RETURNS bigint
LANGUAGE plpgsql
AS $$
DECLARE
    n bigint;
BEGIN
    INSERT INTO latest_risk (
        cell_id, hazard_type, score, class, horizon, pipeline_version,
        computed_at, factors, explanation, history_at, run_id, measured
    )
    SELECT DISTINCT ON (cell_id, hazard_type)
           cell_id, hazard_type, score, class, horizon, pipeline_version,
           computed_at, factors, explanation, computed_at, run_id, measured
    FROM risk_assessments
    WHERE horizon NOT LIKE '+%'
    ORDER BY cell_id, hazard_type, computed_at DESC
    ON CONFLICT (cell_id, hazard_type) DO UPDATE
    SET score            = EXCLUDED.score,
        class            = EXCLUDED.class,
        horizon          = EXCLUDED.horizon,
        pipeline_version = EXCLUDED.pipeline_version,
        computed_at      = EXCLUDED.computed_at,
        factors          = EXCLUDED.factors,
        explanation      = EXCLUDED.explanation,
        history_at       = EXCLUDED.history_at,
        run_id           = EXCLUDED.run_id,
        measured         = EXCLUDED.measured
    WHERE latest_risk.computed_at <= EXCLUDED.computed_at;
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;
END $$;
