-- 124 — ogni spedizione ha una cella o un comune (#884).
--
-- Dalla 123 `cell_id` può essere NULL (spedizione per comune). Una riga con
-- tutti e due nulli non è di nessuno e i lettori la perderebbero in silenzio.
-- NOT VALID poi VALIDATE: il vincolo vale subito per le righe nuove e la
-- verifica delle esistenti non tiene il lock di scrittura.

ALTER TABLE alert_dispatches
    ADD CONSTRAINT alert_dispatches_cell_or_comune_chk
    CHECK (cell_id IS NOT NULL OR istat_code IS NOT NULL) NOT VALID;

ALTER TABLE alert_dispatches VALIDATE CONSTRAINT alert_dispatches_cell_or_comune_chk;
