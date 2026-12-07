-- 114 — le sessioni del planner del laboratorio (#870 parte 2).
--
-- Una riga per ogni `limen lab pianifica`: chi ha proposto (un modello o la
-- baseline senza AI), come è finita e quante richieste ne sono uscite. Serve
-- al circuit breaker (le ultime sessioni del modello) e al confronto planner
-- contro baseline. Le proposte stanno in `lab_proposte` (migrazione 113).

CREATE TABLE IF NOT EXISTS lab_pianificazioni (
    id            bigserial   PRIMARY KEY,
    hazard_type   hazard_type NOT NULL,
    proponente    text        NOT NULL,
    modello       text,
    esito         text        NOT NULL
                  CHECK (esito IN ('ok', 'fallback', 'errore_chiamata', 'saltata')),
    modo          text,
    tentativi     integer     NOT NULL DEFAULT 0 CHECK (tentativi >= 0),
    errori        jsonb       NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(errori) = 'array'),
    prove         integer     NOT NULL DEFAULT 0 CHECK (prove >= 0),
    richieste     integer     NOT NULL DEFAULT 0 CHECK (richieste >= 0),
    registrate    integer[]   NOT NULL DEFAULT '{}',
    in_coda       integer[]   NOT NULL DEFAULT '{}',
    rifiutate     integer     NOT NULL DEFAULT 0 CHECK (rifiutate >= 0),
    doppioni      integer     NOT NULL DEFAULT 0 CHECK (doppioni >= 0),
    oltre_il_tetto integer    NOT NULL DEFAULT 0 CHECK (oltre_il_tetto >= 0),
    iniziata_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (proponente IN ('modello', 'baseline'))
);

CREATE INDEX IF NOT EXISTS lab_pianificazioni_recenti_idx
    ON lab_pianificazioni (proponente, iniziata_at DESC);

-- Il planner gira dove c'è il gateway LLM (il worker), non nel container del
-- laboratorio, che non ha chiavi: il laboratorio legge soltanto.
GRANT SELECT ON lab_pianificazioni TO limen_lab;
