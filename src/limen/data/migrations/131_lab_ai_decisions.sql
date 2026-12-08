-- 131 — il decisore AI del laboratorio e la memoria delle sue decisioni.
--
-- La SPA non ha utenti (epica #69): una decisione «dell'operatore» che nessuno
-- prende resta ferma. Dall'8/12 le prende l'AI di `lab-agents`, il job
-- `limen-lab-decider`, sempre dentro i gate deterministici: un gate fallito è
-- un rifiuto automatico senza modello, e il modello non può dire GO o attivare
-- dove il gate dice no. Ogni decisione resta qui con il suo perché, le prove,
-- il modello che l'ha presa e, più tardi, l'esito (`confirmed`, `reverted`):
-- è la memoria che il decisore rilegge nel prompt delle decisioni successive.
--
-- Una decisione per (soggetto, decisione): il job rieseguito non ne scrive due.
--
-- Anche le decisioni deterministiche del runner del laboratorio sui parametri
-- (attiva, rifiuta, aspetta: `lab_params.consider_experiment`) finiscono qui,
-- con attore `lab-runner:gate` e senza modello: la memoria e la cronologia
-- vedono ogni decisione. Per questo `limen_lab` inserisce, e non cambia esiti.
--
-- Il confine di `limen_lab_agents` (125) si allarga a quello che una decisione
-- esegue, attraverso le stesse funzioni dell'operatore:
--   `esperimenti` (decisione, nota, data e revisione): GO/NO-GO di `lab decidi`;
--   `lab_actions` (solo INSERT): ogni azione resta nel registro con l'attore
--     `ai-decider:<modello>`;
--   `lab_parameter_audit` (solo INSERT) e le funzioni `lab_params_activate`,
--     `lab_params_reject` (129, 130): l'attivazione ricontrolla gate GO, prova
--     prospettica e aggregazione nel database, come per il laboratorio;
--   lettura di `lab_prospective_evidence` (126) e del registro delle azioni (127).
-- Nessun UPDATE su `lab_parameter_versions`, `risk_assessments`, `latest_risk`
-- né sulle allerte: il decisore non tocca i punteggi.

CREATE TABLE IF NOT EXISTS lab_ai_decisions (
    id             bigserial   PRIMARY KEY,
    decided_at     timestamptz NOT NULL DEFAULT now(),
    subject_kind   text        NOT NULL
                   CHECK (subject_kind IN ('planner_proposal', 'experiment', 'parameter_version')),
    subject_id     bigint      NOT NULL,
    subject_label  text        NOT NULL DEFAULT '',
    hazard_type    hazard_type,
    region         text,
    decision       text        NOT NULL
                   CHECK (decision IN ('accept', 'reject', 'go', 'no_go', 'activate', 'hold',
                                       'rollback')),
    rationale_it   text        NOT NULL,
    evidence       jsonb       NOT NULL DEFAULT '{}'::jsonb,
    -- NULL: il soggetto non ha un gate numerico (le proposte del planner).
    gate_passed    boolean,
    confidence     real        CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    -- NULL: decisione presa dal gate, senza chiamare il modello.
    model          text,
    -- La riga di `spesa_llm` della chiamata; niente FK, la spesa ha la sua vita.
    llm_spend_id   bigint,
    actor          text        NOT NULL,
    outcome        text        NOT NULL DEFAULT 'pending'
                   CHECK (outcome IN ('pending', 'confirmed', 'reverted')),
    outcome_at     timestamptz,
    outcome_note   text,
    CONSTRAINT lab_ai_decisions_subject_key UNIQUE (subject_kind, subject_id, decision)
);

CREATE INDEX IF NOT EXISTS lab_ai_decisions_decided_idx ON lab_ai_decisions (decided_at DESC);
CREATE INDEX IF NOT EXISTS lab_ai_decisions_pending_idx
    ON lab_ai_decisions (subject_kind) WHERE outcome = 'pending';

GRANT SELECT ON lab_ai_decisions TO limen_lab, limen_lab_agents;
GRANT INSERT (subject_kind, subject_id, subject_label, hazard_type, region, decision,
              rationale_it, evidence, gate_passed, confidence, model, llm_spend_id, actor)
    ON lab_ai_decisions TO limen_lab;
GRANT USAGE ON SEQUENCE lab_ai_decisions_id_seq TO limen_lab;
GRANT INSERT (subject_kind, subject_id, subject_label, hazard_type, region, decision,
              rationale_it, evidence, gate_passed, confidence, model, llm_spend_id, actor)
    ON lab_ai_decisions TO limen_lab_agents;
GRANT UPDATE (outcome, outcome_at, outcome_note) ON lab_ai_decisions TO limen_lab_agents;
GRANT USAGE ON SEQUENCE lab_ai_decisions_id_seq TO limen_lab_agents;

GRANT SELECT ON lab_prospective_evidence, lab_actions TO limen_lab_agents;
GRANT INSERT (actor, action, target, detail) ON lab_actions TO limen_lab_agents;
GRANT UPDATE (decisione, decisione_nota, decisione_at, review) ON esperimenti TO limen_lab_agents;
GRANT INSERT (version_id, hazard_type, kind, action, dry_run, actor, reasons, checks)
    ON lab_parameter_audit TO limen_lab_agents;
GRANT USAGE ON SEQUENCE lab_actions_id_seq, lab_parameter_audit_id_seq TO limen_lab_agents;
GRANT EXECUTE ON FUNCTION public.lab_params_activate(bigint, bigint, text, jsonb)
    TO limen_lab_agents;
GRANT EXECUTE ON FUNCTION public.lab_params_reject(bigint, text, jsonb, jsonb, boolean)
    TO limen_lab_agents;
