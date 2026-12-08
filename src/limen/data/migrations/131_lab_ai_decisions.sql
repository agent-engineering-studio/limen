-- 131 — il decisore AI del laboratorio e la memoria delle sue decisioni.
--
-- La SPA non ha utenti (epica #69): una decisione «dell'operatore» che nessuno
-- prende resta ferma. Dall'8/12 le prende l'AI di `lab-agents`, il job
-- `limen-lab-decider`, sempre dentro i gate deterministici: un gate fallito è
-- un rifiuto automatico senza modello, e il modello non può dire GO o attivare
-- dove il gate dice no. Ogni decisione resta qui con il suo perché, le prove,
-- il modello che ha risposto e, più tardi, l'esito (`confirmed`, `reverted`,
-- con `outcome_self_assessed` se lo valuta il decisore stesso): è la memoria
-- che il decisore rilegge nel prompt delle decisioni successive.
--
-- Una decisione eseguita per (soggetto, decisione): il job rieseguito non ne
-- scrive due. `hold` (il dubbio: niente cambia, si rivede dopo il
-- raffreddamento) può ripetersi, e non impedisce un `accept`/`activate` dopo.
-- `executed`: NULL mentre l'azione gira (la riga si scrive prima, poi si
-- chiude), vero se è avvenuta, falso se non è avvenuta (soggetto deciso nel
-- frattempo da una persona o dal runner). Le righe non eseguite non si leggono
-- da nessuna parte e non bloccano una decisione futura.
--
-- Le decisioni deterministiche del runner del laboratorio sui parametri
-- (attiva, rifiuta, aspetta: `lab_params.consider_experiment`) finiscono qui
-- con attore `lab-runner:gate` e senza modello, ma solo attraverso
-- `lab_ai_decisions_runner`, SECURITY DEFINER: `limen_lab` non ha l'INSERT
-- sulla tabella, e l'attore non lo sceglie lui.
--
-- Il confine di `limen_lab_agents` (125) si allarga a quello che una decisione
-- esegue, attraverso le stesse funzioni dell'operatore:
--   `esperimenti` (decisione, nota, data e revisione): GO/NO-GO di `lab decide`;
--   `lab_actions` (INSERT, e lettura: l'esito di un GO/NO-GO del decisore è una
--     decisione diversa di una persona registrata lì);
--   `lab_parameter_audit` (solo INSERT) e le funzioni `lab_params_activate`,
--     `lab_params_reject` (129, 130): l'attivazione ricontrolla gate GO, prova
--     prospettica e aggregazione nel database, come per il laboratorio;
--   lettura di `lab_prospective_evidence` (126).
-- Nessun UPDATE su `lab_parameter_versions`, `risk_assessments`, `latest_risk`
-- né sulle allerte: il decisore non tocca i punteggi.

CREATE TABLE IF NOT EXISTS lab_ai_decisions (
    id                     bigserial   PRIMARY KEY,
    decided_at             timestamptz NOT NULL DEFAULT now(),
    subject_kind           text        NOT NULL,
    subject_id             bigint      NOT NULL,
    subject_label          text        NOT NULL DEFAULT '',
    hazard_type            hazard_type,
    region                 text,
    decision               text        NOT NULL,
    rationale_it           text        NOT NULL,
    evidence               jsonb       NOT NULL DEFAULT '{}'::jsonb,
    -- NULL: il soggetto non ha un gate numerico (le proposte del planner).
    gate_passed            boolean,
    confidence             real
                           CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    -- NULL: decisione presa dal gate, senza chiamare il modello.
    model                  text,
    -- La riga di `spesa_llm` della chiamata; niente FK, la spesa ha la sua vita.
    llm_spend_id           bigint,
    actor                  text        NOT NULL,
    executed               boolean,
    outcome                text        NOT NULL DEFAULT 'pending'
                           CHECK (outcome IN ('pending', 'confirmed', 'reverted')),
    outcome_at             timestamptz,
    outcome_note           text,
    outcome_self_assessed  boolean,
    CONSTRAINT lab_ai_decisions_kind_decision CHECK (
        (subject_kind = 'planner_proposal' AND decision IN ('accept', 'reject', 'hold'))
        OR (subject_kind = 'experiment' AND decision IN ('go', 'no_go'))
        OR (subject_kind = 'parameter_version'
            AND decision IN ('activate', 'reject', 'hold', 'rollback'))
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS lab_ai_decisions_subject_idx
    ON lab_ai_decisions (subject_kind, subject_id, decision)
    WHERE decision <> 'hold' AND executed IS NOT FALSE;
CREATE INDEX IF NOT EXISTS lab_ai_decisions_hold_idx
    ON lab_ai_decisions (subject_kind, subject_id, decided_at DESC) WHERE decision = 'hold';
CREATE INDEX IF NOT EXISTS lab_ai_decisions_decided_idx ON lab_ai_decisions (decided_at DESC);
CREATE INDEX IF NOT EXISTS lab_ai_decisions_pending_idx
    ON lab_ai_decisions (subject_kind) WHERE outcome = 'pending';

CREATE OR REPLACE FUNCTION public.lab_ai_decisions_runner(
    p_version_id bigint,
    p_decision text,
    p_rationale text,
    p_evidence jsonb,
    p_gate_passed boolean
) RETURNS bigint
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path = public, pg_temp
AS $function$
DECLARE
    v_hazard hazard_type;
    v_kind   text;
    v_id     bigint;
BEGIN
    IF p_decision NOT IN ('activate', 'reject', 'hold') THEN
        RAISE EXCEPTION 'decisione del runner non ammessa: %', p_decision USING ERRCODE = 'LP002';
    END IF;
    SELECT hazard_type, kind INTO v_hazard, v_kind
    FROM lab_parameter_versions WHERE id = p_version_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'versione % inesistente', p_version_id USING ERRCODE = 'LP002';
    END IF;
    INSERT INTO lab_ai_decisions
        (subject_kind, subject_id, subject_label, hazard_type, decision, rationale_it,
         evidence, gate_passed, actor, executed)
    VALUES (
        'parameter_version', p_version_id,
        v_hazard::text || ' ' || v_kind || ' #' || p_version_id::text,
        v_hazard, p_decision, p_rationale, coalesce(p_evidence, '{}'::jsonb),
        p_gate_passed, 'lab-runner:gate', true
    )
    ON CONFLICT (subject_kind, subject_id, decision)
        WHERE decision <> 'hold' AND executed IS NOT FALSE
        DO NOTHING
    RETURNING id INTO v_id;
    RETURN v_id;
END;
$function$;

REVOKE ALL ON FUNCTION public.lab_ai_decisions_runner(bigint, text, text, jsonb, boolean)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.lab_ai_decisions_runner(bigint, text, text, jsonb, boolean)
    TO limen_lab;

GRANT SELECT ON lab_ai_decisions TO limen_lab, limen_lab_agents;
GRANT INSERT (subject_kind, subject_id, subject_label, hazard_type, region, decision,
              rationale_it, evidence, gate_passed, confidence, model, llm_spend_id, actor,
              executed)
    ON lab_ai_decisions TO limen_lab_agents;
GRANT UPDATE (executed, outcome, outcome_at, outcome_note, outcome_self_assessed)
    ON lab_ai_decisions TO limen_lab_agents;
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
