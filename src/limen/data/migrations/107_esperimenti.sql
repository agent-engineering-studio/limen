-- 107 — il registro degli esperimenti del laboratorio (#834).
--
-- Le misure che decidono se una variante del motore è meglio della v1
-- (backtest su una regione e un periodo, con una pioggia o una soglia
-- diverse) si lanciavano a mano e duravano ore: il 5/12/2026 la sola C9 su
-- tre regioni erano dodici corse, seguite da una sessione. Qui una corsa è
-- una riga: la mette in coda `limen lab aggiungi`, la esegue il container
-- `limen-lab` una alla volta, e la pagina `#/laboratorio` la mostra mentre
-- avanza e quando ha finito.
--
-- Il laboratorio **misura e basta**: nessuna colonna tocca il motore, e
-- `decisione` la scrive solo una persona (`limen lab decidi`). La promozione
-- automatica è vietata (CLAUDE.md, «Promotion gate is operator-driven»).
--
-- `parametri` sono solo le variabili `LIMEN_BACKTEST_*` del comando: il
-- runner rifiuta tutto il resto, quindi una riga non può cambiare l'ambiente
-- del processo oltre la misura. `metriche` è il `.metriche.json` che il
-- backtest scrive accanto al report; `report` e `provenienza` sono il report
-- e il suo gemello, perché la pagina li mostri senza leggere il disco.

CREATE TABLE IF NOT EXISTS esperimenti (
    id           bigserial PRIMARY KEY,
    nome         text        NOT NULL,
    descrizione  text        NOT NULL DEFAULT '',
    hazard_type  hazard_type NOT NULL,
    comando      text        NOT NULL CHECK (comando IN ('backtest')),
    parametri    jsonb       NOT NULL DEFAULT '{}'::jsonb,
    stato        text        NOT NULL DEFAULT 'in_coda'
                 CHECK (stato IN ('in_coda', 'in_corso', 'finito', 'fallito', 'annullato')),
    priorita     integer     NOT NULL DEFAULT 0,
    creato_at    timestamptz NOT NULL DEFAULT now(),
    iniziato_at  timestamptz,
    finito_at    timestamptz,
    avanzamento  jsonb,
    metriche     jsonb,
    report       text,
    provenienza  jsonb,
    errore       text,
    decisione    text CHECK (decisione IN ('GO', 'NO-GO')),
    decisione_nota text,
    decisione_at timestamptz,
    CHECK ((decisione IS NULL) = (decisione_at IS NULL)),
    -- Si decide su una misura, non su una corsa a metà o fallita.
    CHECK (decisione IS NULL OR stato = 'finito'),
    -- Il repo e la pagina li leggono come oggetti.
    CHECK (jsonb_typeof(parametri) = 'object'),
    CHECK (avanzamento IS NULL OR jsonb_typeof(avanzamento) = 'object')
);

-- La coda: il prossimo è il più prioritario, poi il più vecchio.
CREATE INDEX IF NOT EXISTS esperimenti_coda_idx
    ON esperimenti (priorita DESC, creato_at, id) WHERE stato = 'in_coda';
