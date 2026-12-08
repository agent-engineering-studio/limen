-- 122 — l'allerta per comune la calcola limen-core (#884).
--
-- Una riga per (comune, pericolo, giorno, orizzonte): il valore del giorno
-- (massimo sulle sole celle misurate e sulle ore del giorno italiano), la
-- soglia con cui è stato giudicato, lo stato dell'allerta e la versione dei
-- parametri che l'ha calcolato (NULL = la regola di base dello YAML).
-- `horizon_h` 0 è l'osservato, 24/48/72 la previsione.
--
-- `value` NULL e `alert` NULL = comune senza celle misurate: «non misurato»
-- non è «nessun pericolo», e non diventa mai `false`.
--
-- Partizionata per `day` (data locale italiana). Le funzioni
-- `ensure_partitions()` / `drop_expired_partitions()` sono generiche (028,
-- 031) e non si toccano: la tabella entra in `partitions_repo`.
-- Una partizione `_default` raccoglie ciò che arriva prima del suo giorno:
-- righe lì sono un bug, come per le altre tabelle calde.

CREATE TABLE IF NOT EXISTS comune_alerts (
    istat_code        text        NOT NULL,
    hazard_type       hazard_type NOT NULL,
    day               date        NOT NULL,
    horizon_h         integer     NOT NULL,
    value             double precision,
    cutoff            double precision NOT NULL,
    alert             boolean,
    params_version_id bigint      REFERENCES lab_parameter_versions (id),
    computed_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (istat_code, hazard_type, day, horizon_h)
) PARTITION BY RANGE (day);

CREATE TABLE IF NOT EXISTS comune_alerts_default PARTITION OF comune_alerts DEFAULT;

CREATE INDEX IF NOT EXISTS comune_alerts_hazard_day_idx
    ON comune_alerts (hazard_type, horizon_h, day DESC);

SELECT ensure_partitions('comune_alerts', 7);

GRANT SELECT ON comune_alerts TO limen_lab, limen_tiles;
