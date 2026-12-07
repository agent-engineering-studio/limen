-- 109 — holdout sigillato a rotazione e registro delle esposizioni (#873).
--
-- Gli eventi successivi alla data di congelamento di un pericolo stanno in un
-- periodo sigillato: una corsa del laboratorio la cui finestra di date lo tocca
-- è un tentativo finale e consuma il budget dichiarato qui, prima di misurare;
-- a budget esaurito il laboratorio la rifiuta. Quando un periodo è speso
-- (`spent_at`) entra nella calibrazione e se ne apre uno nuovo dalla data di
-- allora: l'auto-tuning impara dagli eventi nuovi e una fetta resta intatta.
--
-- Ogni corsa scrive la finestra che ha letto in `lab_exposures`: un periodo
-- già consultato non torna vergine, e il registro dice da chi.

CREATE TABLE IF NOT EXISTS lab_holdouts (
    id                    bigserial   PRIMARY KEY,
    hazard_type           hazard_type NOT NULL,
    starts_on             date        NOT NULL,
    ends_on               date,
    final_attempt_budget  integer     NOT NULL CHECK (final_attempt_budget >= 0),
    spent_at              timestamptz,
    created_at            timestamptz NOT NULL DEFAULT now(),
    CHECK (ends_on IS NULL OR ends_on >= starts_on)
);

-- Un solo periodo aperto per pericolo.
CREATE UNIQUE INDEX IF NOT EXISTS lab_holdouts_open_idx
    ON lab_holdouts (hazard_type) WHERE spent_at IS NULL;

CREATE TABLE IF NOT EXISTS lab_exposures (
    id               bigserial   PRIMARY KEY,
    -- Senza cascade: cancellare un esperimento non restituisce il tentativo
    -- finale che ha speso.
    experiment_id    bigint      NOT NULL REFERENCES esperimenti (id),
    attempt          integer     NOT NULL,
    command          text        NOT NULL,
    hazard_type      hazard_type,
    region           text,
    starts_on        date,
    ends_on          date        NOT NULL,
    holdout_id       bigint      REFERENCES lab_holdouts (id),
    -- Vero quando la corsa ha consumato un tentativo finale del periodo
    -- sigillato; falso per i report di monitoraggio, che lo leggono senza
    -- sceglierci niente.
    final_attempt    boolean     NOT NULL DEFAULT false,
    recorded_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS lab_exposures_holdout_idx
    ON lab_exposures (holdout_id) WHERE final_attempt;

-- Congelamento del 7/12/2026, deciso prima di qualunque benchmark finito:
-- tre tentativi finali per pericolo.
INSERT INTO lab_holdouts (hazard_type, starts_on, final_attempt_budget)
SELECT h, DATE '2026-12-07', 3
FROM unnest(ARRAY['landslide', 'flood', 'wildfire']::hazard_type[]) AS h
WHERE NOT EXISTS (SELECT 1 FROM lab_holdouts WHERE hazard_type = h AND spent_at IS NULL);
