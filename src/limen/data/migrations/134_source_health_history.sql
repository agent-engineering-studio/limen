-- 134 — lo storico delle chiamate alle fonti esterne (#842, epic #848).
--
-- `salute_fonti` (088, 117) tiene una riga per fonte: «adesso va?». La pagina
-- «Salute delle sorgenti» vuole anche «come è andata questa settimana», per
-- distinguere una fonte che cade ogni notte da una caduta una volta sola.
--
-- Una riga per esito, accodata dal battito del worker accanto all'aggiornamento
-- di `salute_fonti` (`salute_repo.riversa`): per ogni fonte chiamata
-- dall'ultimo battito, l'ultimo successo e/o l'ultimo errore, con lo stato HTTP
-- e il messaggio in italiano. Mai UPDATE: è un registro. Una riga è un battito
-- con quell'esito, non una chiamata: mille chiamate fra due battiti sono una
-- riga sola.
--
-- Tabella semplice e non partizionata: con il battito a 60 s il tetto è
-- 8 fonti × 2 esiti × 1440 battiti ≈ 23.000 righe al giorno, in pratica
-- poche migliaia (un battito scrive solo le fonti chiamate da quello prima),
-- l'ordine di grandezza di `job_runs`. La retention è un DELETE notturno delle
-- righe più vecchie di `SCHEDULER__SOURCE_HEALTH_RETENTION_DAYS` (30 giorni,
-- mai meno: è la finestra più lunga che l'API chiede), come la purga di
-- `job_runs`: le partizioni servono ai gigabyte al giorno.
--
-- Nessuna colonna geometry, nessun GRANT a `limen_tiles`. I due ruoli del
-- laboratorio leggono `salute_fonti` (110, 125) e leggono anche questa;
-- nessuno dei due la scrive.

CREATE TABLE IF NOT EXISTS source_health_events (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source       text NOT NULL,
    at           timestamptz NOT NULL,
    outcome      text NOT NULL CHECK (outcome IN ('ok', 'error')),
    http_status  integer,
    detail       text,
    recorded_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (outcome = 'error' OR (http_status IS NULL AND detail IS NULL))
);

-- La lettura è sempre una fonte e una finestra all'indietro.
CREATE INDEX IF NOT EXISTS source_health_events_source_at_idx
    ON source_health_events (source, at DESC);
-- La purga notturna taglia su `at` per tutte le fonti.
CREATE INDEX IF NOT EXISTS source_health_events_at_idx
    ON source_health_events (at);

GRANT SELECT ON source_health_events TO limen_lab, limen_lab_agents;
