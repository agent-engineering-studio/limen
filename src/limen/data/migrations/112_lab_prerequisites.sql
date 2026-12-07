-- 112 — prerequisiti fra le corse del laboratorio (#876).
--
-- `dipende_da` sono i nomi di altre corse che devono essere finite prima che
-- questa possa partire (es. la ricerca della regola d'allerta, #872, legge le
-- serie scritte dai benchmark, #894). Per nome e non per id: il programma
-- (`config/lab_programma.yaml`) mette in coda per nome. La scelta della
-- prossima corsa è in `limen.core.lab_scheduler`.
--
-- Una colonna con default costante: in PostgreSQL 16 è solo metadati, la
-- tabella non si riscrive. Il grant a tabella intera della 110 su
-- `esperimenti` copre anche la colonna nuova.

ALTER TABLE esperimenti
    ADD COLUMN IF NOT EXISTS dipende_da text[] NOT NULL DEFAULT '{}';

-- Da quando la corsa aspetta: l'attesa dello scheduler conta da qui, non
-- dalla creazione. Una corsa rimessa in coda (`riprova`, o ripresa dopo
-- un'interruzione) riparte da zero.
ALTER TABLE esperimenti
    ADD COLUMN IF NOT EXISTS in_coda_da timestamptz;

-- Le riprese automatiche dopo un'interruzione dall'ultima volta che un
-- operatore l'ha rimessa in coda: il tetto `max_interrupted_retries` vale da
-- lì, non su tutta la storia.
ALTER TABLE esperimenti
    ADD COLUMN IF NOT EXISTS ripresi_auto integer NOT NULL DEFAULT 0;
