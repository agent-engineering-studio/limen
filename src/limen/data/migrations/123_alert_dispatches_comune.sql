-- 123 — l'allerta pubblica per comune ha la sua deduplica (#884).
--
-- Con `ALERT__LEVEL=comune` una spedizione è di un comune, non di una cella:
-- `istat_code` la identifica e `cell_id` resta NULL. Le righe di prima
-- (a cella) non cambiano: hanno `istat_code` NULL e `cell_id` pieno.

ALTER TABLE alert_dispatches ADD COLUMN IF NOT EXISTS istat_code text;
ALTER TABLE alert_dispatches ALTER COLUMN cell_id DROP NOT NULL;

CREATE INDEX IF NOT EXISTS alert_dispatches_comune_hazard_time_idx
    ON alert_dispatches (istat_code, hazard_type, dispatched_at DESC)
    WHERE istat_code IS NOT NULL;

-- Gli aggregati scritti dalla regola del comune (notifications.comune_dispatch)
-- si distinguono da quelli dell'executor per cella: a `level=comune` una cella
-- in escalation cinematica scrive un aggregato «sent» col codice del comune, e
-- quello non deve zittire l'allerta del comune per il resto del giorno.
ALTER TABLE alert_aggregates ADD COLUMN IF NOT EXISTS comune_rule boolean NOT NULL DEFAULT false;
