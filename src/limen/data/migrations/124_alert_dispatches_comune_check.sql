-- 124 — spedizioni per comune: vincolo e dedup delle previsioni (#884).
--
-- 1. Dalla 123 `alert_dispatches.cell_id` può essere NULL (spedizione per
--    comune). Una riga con cella e comune entrambi nulli non è di nessuno e i
--    lettori la perderebbero in silenzio: CHECK. Ogni migrazione gira in una
--    transazione sola, quindi NOT VALID + VALIDATE non accorcia il lock;
--    la tabella è piccola (una riga per spedizione), e la scansione costa
--    millisecondi.
-- 2. La previsione per comune (`ALERT__LEVEL=comune`) si deduplica per
--    (comune, pericolo, orizzonte, giorno di destinazione) nel suo registro,
--    `forecast_dispatches`, che resta separato da `alert_dispatches` di
--    proposito: una previsione non deve mai zittire un'allerta operativa.
--    Le righe per AOI di prima hanno le due colonne NULL.

ALTER TABLE alert_dispatches
    ADD CONSTRAINT alert_dispatches_cell_or_comune_chk
    CHECK (cell_id IS NOT NULL OR istat_code IS NOT NULL) NOT VALID;

ALTER TABLE alert_dispatches VALIDATE CONSTRAINT alert_dispatches_cell_or_comune_chk;

ALTER TABLE forecast_dispatches ADD COLUMN IF NOT EXISTS istat_code text;
ALTER TABLE forecast_dispatches ADD COLUMN IF NOT EXISTS target_day date;

CREATE INDEX IF NOT EXISTS forecast_dispatches_comune_idx
    ON forecast_dispatches (istat_code, hazard_type, horizon_h, target_day)
    WHERE istat_code IS NOT NULL;

-- Le due colonne vanno insieme: una riga per comune ha il giorno di
-- destinazione, una per AOI non ha né l'uno né l'altro.
ALTER TABLE forecast_dispatches
    ADD CONSTRAINT forecast_dispatches_comune_day_chk
    CHECK ((istat_code IS NULL) = (target_day IS NULL)) NOT VALID;

ALTER TABLE forecast_dispatches VALIDATE CONSTRAINT forecast_dispatches_comune_day_chk;
