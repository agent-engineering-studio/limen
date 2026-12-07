-- 111 — registro versionato dei parametri del laboratorio e audit (#880).
--
-- Una riga per ogni versione proposta di una famiglia di parametri (oggi la
-- regola d'allerta, #872), con l'impronta, il verdetto del gate e da quale
-- esperimento viene. Al più una versione attiva per pericolo e tipo (indice
-- unico parziale): lo scambio è atomico e passa da un compare-and-swap sulla
-- versione attiva attesa (`lab_parameters_repo.activate`). Una versione
-- attiva non cambia le allerte pubbliche: la legge solo l'ombra del
-- laboratorio (docs/architecture.md, «Promozione dei parametri»).
--
-- L'audit registra ogni decisione, anche quelle in prova (`dry_run`, con
-- LAB__APPLY spento): cosa sarebbe successo, perché, e chi l'ha deciso.

CREATE TABLE IF NOT EXISTS lab_parameter_versions (
    id                    bigserial   PRIMARY KEY,
    hazard_type           hazard_type NOT NULL,
    kind                  text        NOT NULL,
    params                jsonb       NOT NULL,
    params_sha256         text        NOT NULL,
    status                text        NOT NULL DEFAULT 'proposed'
                          CHECK (status IN ('proposed', 'rejected', 'active', 'retired', 'rolled_back')),
    source_experiment_id  bigint      REFERENCES esperimenti (id),
    gate                  jsonb,
    previous_id           bigint      REFERENCES lab_parameter_versions (id),
    created_at            timestamptz NOT NULL DEFAULT now(),
    activated_at          timestamptz,
    ended_at              timestamptz
);

CREATE UNIQUE INDEX IF NOT EXISTS lab_parameter_versions_active_idx
    ON lab_parameter_versions (hazard_type, kind) WHERE status = 'active';
-- La stessa proposta dallo stesso esperimento non entra due volte; anche
-- senza esperimento (NULLS NOT DISTINCT), se no ON CONFLICT non scatta mai.
CREATE UNIQUE INDEX IF NOT EXISTS lab_parameter_versions_source_idx
    ON lab_parameter_versions (source_experiment_id, params_sha256) NULLS NOT DISTINCT;

CREATE TABLE IF NOT EXISTS lab_parameter_audit (
    id           bigserial   PRIMARY KEY,
    version_id   bigint      REFERENCES lab_parameter_versions (id),
    hazard_type  hazard_type NOT NULL,
    kind         text        NOT NULL,
    action       text        NOT NULL
                 CHECK (action IN ('propose', 'reject', 'hold', 'activate', 'rollback')),
    dry_run      boolean     NOT NULL,
    actor        text        NOT NULL,
    reasons      jsonb       NOT NULL DEFAULT '[]'::jsonb,
    checks       jsonb,
    at           timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS lab_parameter_audit_hazard_idx
    ON lab_parameter_audit (hazard_type, kind, at DESC);

-- Il laboratorio propone, decide e (con LAB__APPLY) attiva: il ruolo della
-- migrazione 110 scrive qui e da nessun'altra parte. Le versioni non si
-- cancellano, l'audit non si riscrive, e di una versione cambiano solo stato
-- e date: parametri, impronta e gate restano quelli proposti.
-- Una riga nuova nasce sempre `proposed`: lo stato non si sceglie all'insert.
GRANT SELECT ON lab_parameter_versions TO limen_lab;
GRANT INSERT (hazard_type, kind, params, params_sha256, source_experiment_id, gate)
    ON lab_parameter_versions TO limen_lab;
GRANT UPDATE (status, previous_id, activated_at, ended_at) ON lab_parameter_versions TO limen_lab;
GRANT SELECT, INSERT ON lab_parameter_audit TO limen_lab;
GRANT USAGE ON SEQUENCE lab_parameter_versions_id_seq, lab_parameter_audit_id_seq TO limen_lab;
