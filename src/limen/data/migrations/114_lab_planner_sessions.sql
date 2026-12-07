-- 114 — le sessioni del planner del laboratorio (#870 parte 2).
--
-- Una riga per ogni `limen lab plan`: chi ha proposto (il modello o la
-- baseline senza AI), come è finita e quante richieste ne sono uscite. Serve
-- al circuit breaker (le ultime sessioni del modello) e al confronto planner
-- contro baseline. Le proposte stanno in `lab_proposte` (migrazione 113).

CREATE TABLE IF NOT EXISTS lab_planner_sessions (
    id            bigserial   PRIMARY KEY,
    hazard_type   hazard_type NOT NULL,
    proposer      text        NOT NULL CHECK (proposer IN ('model', 'baseline')),
    model         text,
    outcome       text        NOT NULL
                  CHECK (outcome IN ('ok', 'fallback', 'call_error', 'skipped')),
    mode          text,
    attempts      integer     NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    errors        jsonb       NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(errors) = 'array'),
    evidence      integer     NOT NULL DEFAULT 0 CHECK (evidence >= 0),
    requests      integer     NOT NULL DEFAULT 0 CHECK (requests >= 0),
    registered    bigint[]    NOT NULL DEFAULT '{}',
    enqueued      bigint[]    NOT NULL DEFAULT '{}',
    rejected      integer     NOT NULL DEFAULT 0 CHECK (rejected >= 0),
    duplicates    integer     NOT NULL DEFAULT 0 CHECK (duplicates >= 0),
    over_cap      integer     NOT NULL DEFAULT 0 CHECK (over_cap >= 0),
    -- Quando la sessione è stata scritta, cioè alla fine, dopo la chiamata:
    -- il raffreddamento del circuit breaker parte da qui.
    recorded_at   timestamptz NOT NULL DEFAULT now(),
    -- La baseline non chiama nessuno: non può fallire né essere saltata.
    CHECK (proposer <> 'baseline' OR outcome = 'ok')
);

CREATE INDEX IF NOT EXISTS lab_planner_sessions_recent_idx
    ON lab_planner_sessions (proposer, recorded_at DESC);

-- Il planner gira dove c'è il gateway LLM (il worker), non nel container del
-- laboratorio, che non ha chiavi: il laboratorio legge soltanto.
GRANT SELECT ON lab_planner_sessions TO limen_lab;
