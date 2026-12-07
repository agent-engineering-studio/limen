-- 113 — le proposte del planner del laboratorio (#870).
--
-- Una riga per ogni misura proposta da un modello e validata dal broker
-- (`limen.core.lab_broker`): la richiesta, l'ipotesi con le prove citate, la
-- corsa che ne verrebbe (comando e parametri già validati contro
-- config/lab_spazio.yaml, con la sua impronta) e l'esito. Una proposta non è
-- una corsa: diventa una riga di `esperimenti` solo quando un operatore la
-- accetta, o con LAB__PLANNER_ENQUEUE=true.

-- La FK prende un lock su `esperimenti`: meglio fallire puliti che restare
-- in coda dietro una transazione lunga del laboratorio.
SET LOCAL lock_timeout = '5s';

CREATE TABLE IF NOT EXISTS lab_proposte (
    id              bigserial   PRIMARY KEY,
    hazard_type     hazard_type NOT NULL,
    comando         text        NOT NULL,
    parametri       jsonb       NOT NULL,
    identita        text        NOT NULL,
    nome            text        NOT NULL,
    ipotesi         jsonb       NOT NULL,
    prove           text[]      NOT NULL DEFAULT '{}',
    spazio_sha256   text        NOT NULL,
    modello         text,
    stato           text        NOT NULL DEFAULT 'proposta'
                    CHECK (stato IN ('proposta', 'rifiutata', 'accettata')),
    motivi          jsonb       NOT NULL DEFAULT '[]'::jsonb,
    esperimento_id  bigint      REFERENCES esperimenti (id),
    deciso_da       text,
    deciso_at       timestamptz,
    creata_at       timestamptz NOT NULL DEFAULT now(),
    CHECK (jsonb_typeof(parametri) = 'object'),
    CHECK (jsonb_typeof(ipotesi) = 'object'),
    CHECK (jsonb_typeof(motivi) = 'array'),
    CHECK (stato <> 'accettata' OR esperimento_id IS NOT NULL),
    CHECK ((deciso_da IS NULL) = (deciso_at IS NULL)),
    CHECK ((stato = 'proposta') = (deciso_at IS NULL))
);

-- La stessa misura proposta due volte, mentre la prima aspetta, è una sola.
CREATE UNIQUE INDEX IF NOT EXISTS lab_proposte_aperte_idx
    ON lab_proposte (identita) WHERE stato = 'proposta';

-- Il laboratorio registra e decide; una proposta non si cancella e i suoi
-- contenuti non si riscrivono: cambiano solo stato, motivi e decisione.
GRANT SELECT ON lab_proposte TO limen_lab;
GRANT INSERT (hazard_type, comando, parametri, identita, nome, ipotesi, prove,
              spazio_sha256, modello, motivi)
    ON lab_proposte TO limen_lab;
GRANT UPDATE (stato, motivi, esperimento_id, deciso_da, deciso_at) ON lab_proposte TO limen_lab;
GRANT USAGE ON SEQUENCE lab_proposte_id_seq TO limen_lab;
