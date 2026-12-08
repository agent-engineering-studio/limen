-- 127 — supervisione del laboratorio: la pausa e il registro delle azioni dell'operatore.
--
-- `lab_control` ha una riga sola: `paused` ferma le corse nuove della coda
-- (una corsa in corso finisce) e il job `limen-lab-planner` di lab-agents. Non
-- ferma narrativa, raccolta degli eventi, fedeltà né qualità dei dati.
-- `lab_actions` registra ogni azione umana, da terminale (`cli:<utente>`) o via
-- MCP (`mcp`): è solo in aggiunta, non si riscrive.
--
-- `limen_lab` (container `lab` e `lab-api`) scrive la pausa e il registro: le
-- azioni sulla coda (esperimenti) e sui parametri (lab_parameter_*) li aveva
-- già dalla 110 e dalla 111. `limen_lab_agents` (125) legge solo la pausa.

CREATE TABLE IF NOT EXISTS lab_control (
    id         smallint    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    paused     boolean     NOT NULL DEFAULT false,
    changed_at timestamptz NOT NULL DEFAULT now(),
    changed_by text        NOT NULL DEFAULT 'init'
);

INSERT INTO lab_control (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS lab_actions (
    id     bigserial   PRIMARY KEY,
    at     timestamptz NOT NULL DEFAULT now(),
    actor  text        NOT NULL,
    action text        NOT NULL,
    target text        NOT NULL DEFAULT '',
    detail jsonb       NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS lab_actions_at_idx ON lab_actions (at DESC);

GRANT SELECT ON lab_control, lab_actions TO limen_lab;
GRANT UPDATE (paused, changed_at, changed_by) ON lab_control TO limen_lab;
GRANT INSERT (actor, action, target, detail) ON lab_actions TO limen_lab;
GRANT USAGE ON SEQUENCE lab_actions_id_seq TO limen_lab;
GRANT SELECT ON lab_control TO limen_lab_agents;
