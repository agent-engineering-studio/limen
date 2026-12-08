-- 126 — la prova prospettica in ombra delle proposte del laboratorio (#876).
--
-- Una riga per ogni misura di una versione proposta (`lab_parameter_versions`)
-- sul periodo sigillato, dopo la proposta, contro la regola di riferimento:
-- la versione attiva al momento della misura (`reference_version_id`), o la
-- base dello YAML del pericolo se è NULL. Le due regole sono lette sugli
-- stessi comuni-giorno di `comune_alerts` (orizzonte 0). `decide` legge
-- l'ultima riga della versione: una riga misurata contro un riferimento che
-- non è più quello attivo non vale.
--
-- `lead_recall` / `reference_lead_recall` / `load` / `reference_load` NULL = non
-- misurabili (nessun evento giudicabile, nessun giorno misurato): mai zero.
-- `reference_load` serve a `decide`: più recall comprata con troppe allerte in
-- più del riferimento (`prospective.load_tolerance`) non attiva.
--
-- La scrive il comando `prospective-shadow`, una corsa del laboratorio che si
-- collega come `limen_lab`: il ruolo la inserisce e la legge, non la cambia.
-- Il resto di quello che il comando legge (`comune_alerts` 122,
-- `lab_parameter_versions` 111, `lab_holdouts` e il catalogo della verità 110)
-- il ruolo lo legge già.

CREATE TABLE IF NOT EXISTS lab_prospective_evidence (
    id                     bigserial   PRIMARY KEY,
    version_id             bigint      NOT NULL REFERENCES lab_parameter_versions (id),
    reference_version_id   bigint      REFERENCES lab_parameter_versions (id),
    hazard_type            hazard_type NOT NULL,
    measured_from          timestamptz NOT NULL,
    measured_to            timestamptz NOT NULL,
    events                 integer     NOT NULL CHECK (events >= 0),
    episodes               integer     NOT NULL CHECK (episodes >= 0),
    lead_recall            double precision,
    reference_lead_recall  double precision,
    load                   double precision,
    reference_load         double precision,
    computed_at            timestamptz NOT NULL DEFAULT now(),
    CHECK (measured_to >= measured_from),
    CHECK (episodes <= events),
    CHECK (lead_recall BETWEEN 0 AND 1),
    CHECK (reference_lead_recall BETWEEN 0 AND 1),
    CHECK (load >= 0),
    CHECK (reference_load >= 0)
);

-- L'ultima evidenza di una versione.
CREATE INDEX IF NOT EXISTS lab_prospective_evidence_version_idx
    ON lab_prospective_evidence (version_id, computed_at DESC, id DESC);

GRANT SELECT, INSERT ON lab_prospective_evidence TO limen_lab;
GRANT USAGE ON SEQUENCE lab_prospective_evidence_id_seq TO limen_lab;
