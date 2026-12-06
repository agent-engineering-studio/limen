-- 108 — memoria degli esperimenti: identità, tentativi immutabili, battito (#871).
--
-- Fino a qui una riga di `esperimenti` era insieme la misura e la sua ultima
-- corsa: `limen lab riprova` azzerava errore e metriche, e il runner cancellava
-- i file della corsa precedente nella cartella dell'id. Il 6/12/2026 sei
-- tentativi di Lombardia e Piemonte (uccisi dalla memoria, poi dalla VM) non
-- lasciavano traccia se non nei log del container.
--
-- `identita` è lo sha256 del JSON canonico di comando, pericolo, parametri e
-- argomenti (`limen.core.lab.identita`): la stessa misura sotto un altro nome
-- non torna in coda. Ogni corsa è un tentativo numerato, con la sua cartella,
-- il commit, il codice d'uscita, le risorse misurate, metriche ed errore: un
-- tentativo chiuso non si riscrive. Le righe di prima restano a `tentativo = 0`,
-- senza tentativi registrati: la loro storia non c'è, e non si inventa.
--
-- `runner` e `battito_at` dicono chi sta correndo e quando ha dato l'ultimo
-- segno di vita: al riavvio un runner chiude come interrotte solo le sue corse
-- o quelle senza battito recente, non quelle di un altro runner vivo.

ALTER TABLE esperimenti ADD COLUMN IF NOT EXISTS identita text;
ALTER TABLE esperimenti ADD COLUMN IF NOT EXISTS tentativo integer NOT NULL DEFAULT 0;
ALTER TABLE esperimenti ADD COLUMN IF NOT EXISTS runner text;
ALTER TABLE esperimenti ADD COLUMN IF NOT EXISTS battito_at timestamptz;

CREATE INDEX IF NOT EXISTS esperimenti_identita_idx ON esperimenti (identita);

CREATE TABLE IF NOT EXISTS esperimenti_tentativi (
    esperimento_id bigint      NOT NULL REFERENCES esperimenti (id) ON DELETE CASCADE,
    numero         integer     NOT NULL CHECK (numero >= 1),
    stato          text        NOT NULL DEFAULT 'in_corso'
                   CHECK (stato IN ('in_corso', 'finito', 'fallito')),
    runner         text        NOT NULL,
    iniziato_at    timestamptz NOT NULL DEFAULT now(),
    finito_at      timestamptz,
    cartella       text        NOT NULL,
    commit_sha     text,
    codice_uscita  integer,
    errore         text,
    metriche       jsonb,
    provenienza    jsonb,
    -- Picco di memoria e CPU del processo figlio, quando il sistema li dà.
    risorse        jsonb,
    PRIMARY KEY (esperimento_id, numero),
    CHECK ((stato = 'in_corso') = (finito_at IS NULL)),
    CHECK (risorse IS NULL OR jsonb_typeof(risorse) = 'object')
);
