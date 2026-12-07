-- 119 — l'impronta di ogni corsa del laboratorio (#871).
--
-- `identita` (108) dice che cosa misura una corsa, ed è la stessa su ogni
-- commit. `fingerprint` è lo sha256 del JSON canonico di misura **più** commit,
-- `model_version` e sha256 dello YAML del pericolo, impronta del catalogo
-- della verità, ultime versioni di `dataset_versions` e sha256 degli ingressi
-- (`limen.core.lab_fingerprint`): la stessa impronta deve dare gli stessi
-- numeri. `fingerprint_inputs` è il documento improntato, perché due impronte
-- diverse si spieghino senza rifare il calcolo.
--
-- Su `esperimenti` è l'impronta al momento della messa in coda (`limen lab
-- aggiungi`); su `esperimenti_tentativi` quella del codice e dei dati con cui
-- il tentativo è davvero partito. Colonne nulle senza default: solo metadati,
-- nessuna tabella si riscrive, e le righe di prima restano senza impronta,
-- perché non si inventa. I grant della 110 sono a tabella intera e coprono le
-- colonne nuove.

ALTER TABLE esperimenti ADD COLUMN IF NOT EXISTS fingerprint text;
ALTER TABLE esperimenti ADD COLUMN IF NOT EXISTS fingerprint_inputs jsonb;
ALTER TABLE esperimenti_tentativi ADD COLUMN IF NOT EXISTS fingerprint text;
ALTER TABLE esperimenti_tentativi ADD COLUMN IF NOT EXISTS fingerprint_inputs jsonb;

CREATE INDEX IF NOT EXISTS esperimenti_fingerprint_idx
    ON esperimenti (fingerprint) WHERE fingerprint IS NOT NULL;
CREATE INDEX IF NOT EXISTS esperimenti_tentativi_fingerprint_idx
    ON esperimenti_tentativi (fingerprint) WHERE fingerprint IS NOT NULL;
-- `limen lab storia <issue>`.
CREATE INDEX IF NOT EXISTS esperimenti_issue_idx
    ON esperimenti (issue) WHERE issue IS NOT NULL;
