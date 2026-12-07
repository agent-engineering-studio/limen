-- 115 — le campagne a più fedeltà del laboratorio (#876, limen-ml#15).
--
-- Una campagna confronta i punti della griglia di una manopola del planner
-- con il successive halving di `limen_ml.fidelity`. `state` è lo stato JSON
-- della politica (`SuccessiveHalving.state()`), ripristinabile: il
-- laboratorio lo riprende a ogni corsa finita. `lab_campaign_runs` lega ogni
-- valutazione (candidato × gradino × sottoinsieme) alla corsa in
-- `esperimenti` che la misura.

-- Le FK prendono un lock su `esperimenti`: meglio fallire puliti che restare
-- in coda dietro una transazione lunga del laboratorio.
SET LOCAL lock_timeout = '5s';

CREATE TABLE IF NOT EXISTS lab_campaigns (
    id              bigserial   PRIMARY KEY,
    hazard_type     hazard_type NOT NULL,
    command         text        NOT NULL,
    knob            text        NOT NULL,
    strategy        text        NOT NULL CHECK (strategy IN ('halving', 'random')),
    config_sha256   text        NOT NULL,
    -- La scala com'era alla partenza (gradini, costi, holdout): la campagna
    -- riprende con quella anche se lo YAML cambia; il broker ricontrolla il
    -- sigillato a ogni corsa messa in coda.
    ladder          jsonb       NOT NULL,
    candidates      jsonb       NOT NULL,
    state           jsonb       NOT NULL,
    status          text        NOT NULL DEFAULT 'running'
                    CHECK (status IN ('running', 'done', 'cancelled')),
    selected        text,
    selected_on     text,
    spent_hours     double precision NOT NULL DEFAULT 0,
    created_by      text        NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (jsonb_typeof(candidates) = 'object'),
    CHECK (jsonb_typeof(ladder) = 'object'),
    CHECK (jsonb_typeof(state) = 'object'),
    CHECK ((selected IS NULL) = (selected_on IS NULL)),
    CHECK (status = 'done' OR selected IS NULL)
);

-- Una campagna alla volta per pericolo e strategia: due campagne uguali in
-- parallelo raddoppierebbero il costo senza dire niente di più.
CREATE UNIQUE INDEX IF NOT EXISTS lab_campaigns_running_idx
    ON lab_campaigns (hazard_type, strategy) WHERE status = 'running';

CREATE TABLE IF NOT EXISTS lab_campaign_runs (
    campaign_id     bigint      NOT NULL REFERENCES lab_campaigns (id),
    candidate       text        NOT NULL,
    fidelity        text        NOT NULL,
    subset          text        NOT NULL,
    experiment_id   bigint      NOT NULL REFERENCES esperimenti (id),
    -- Una corsa già fatta (stessa identità) è riusata e non costa niente (#871).
    reused          boolean     NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (campaign_id, candidate, fidelity, subset)
);

CREATE INDEX IF NOT EXISTS lab_campaign_runs_experiment_idx
    ON lab_campaign_runs (experiment_id);

-- Il laboratorio fa avanzare le campagne a fine corsa: legge, aggiorna lo
-- stato e mette in coda il gradino dopo. Non cancella niente.
GRANT SELECT ON lab_campaigns, lab_campaign_runs TO limen_lab;
GRANT UPDATE (state, status, selected, selected_on, spent_hours, updated_at)
    ON lab_campaigns TO limen_lab;
GRANT INSERT (campaign_id, candidate, fidelity, subset, experiment_id, reused)
    ON lab_campaign_runs TO limen_lab;
-- Una campagna la crea l'operatore dal worker (`limen lab campaign start`):
-- niente INSERT su lab_campaigns per il laboratorio.
