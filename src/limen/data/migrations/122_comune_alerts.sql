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
-- `measured_now`: per l'orizzonte 0, vero se l'ultima ora di sweep del giorno
-- aveva almeno una cella misurata nel comune. Il valore del giorno è il
-- massimo sulle ore misurate: durante un guasto in corso resterebbe quello
-- calmo del mattino. Una riga con `alert` falso e `measured_now` falso si
-- legge «non misurato adesso», mai «nessuna allerta»; `alert` vero resta vero,
-- perché è stato misurato. Per le previsioni è vero se la corsa appena finita
-- ha misurato il comune (`value` non nullo). Il default falso è la direzione
-- prudente: una riga scritta senza saperlo non passa per calma.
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
    -- Rispecchia `FORECAST_HORIZONS` più lo 0: un orizzonte nuovo vuole una migrazione.
    horizon_h         integer     NOT NULL CHECK (horizon_h IN (0, 24, 48, 72)),
    value             double precision,
    cutoff            double precision NOT NULL,
    alert             boolean,
    measured_now      boolean     NOT NULL DEFAULT false,
    -- Le celle misurate entrate nel valore: il `cells_count` dell'aggregato
    -- che la spedizione scrive in `alert_aggregates` (vincolo > 0, 039).
    cells_measured    integer     NOT NULL DEFAULT 0 CHECK (cells_measured >= 0),
    -- Orizzonte 0: l'istante dell'ultima lettura misurata del comune nel
    -- giorno. Chi legge oggi la confronta con l'orologio: uno sweep nazionale
    -- fallito o il worker fermo non riscrivono la riga, che resterebbe calma.
    -- NULL per le previsioni e per il comune senza celle misurate.
    last_measured_at  timestamptz,
    params_version_id bigint      REFERENCES lab_parameter_versions (id),
    computed_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (istat_code, hazard_type, day, horizon_h),
    CHECK (value IS NOT NULL OR alert IS NULL)
) PARTITION BY RANGE (day);

CREATE TABLE IF NOT EXISTS comune_alerts_default PARTITION OF comune_alerts DEFAULT;

-- Serve a `_HISTORY_SQL` e `_RUN_SQL` (pericolo, orizzonte, intervallo di
-- giorni): la chiave primaria comincia dal comune e non li copre.
CREATE INDEX IF NOT EXISTS comune_alerts_hazard_day_idx
    ON comune_alerts (hazard_type, horizon_h, day DESC);

-- Anche due giorni nel passato: il calcolo scrive il giorno appena finito, e
-- una riga in `_default` è un bug.
SELECT ensure_partitions(
    'comune_alerts',
    (now() AT TIME ZONE 'UTC')::date - 2,
    (now() AT TIME ZONE 'UTC')::date + 7
);

-- Solo il laboratorio la legge (`prospective-shadow`, i confronti): le tile
-- non la usano. `limen_lab_agents` (125) la legge con il suo SELECT su tutto.
GRANT SELECT ON comune_alerts TO limen_lab;
