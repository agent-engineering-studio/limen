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
