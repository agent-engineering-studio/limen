-- 128 — le correzioni del catalogo della verità, con il loro registro (#884, §2-ter).
--
-- Una correzione non riscrive le fonti: `verifiche_eventi`, `landslide_events`
-- e le altre tabelle restano come sono arrivate. Questa tabella è uno strato
-- sopra il catalogo che costruisce `core/truth_quality.build_catalogue`, e le
-- misure sul catalogo (catalogo-verita, benchmark, tune-alert-rule,
-- prospective-shadow, active-health, eo-quality-report, truth-audit, analogs)
-- la leggono con le segnalazioni. I backtest e il gate ML no: leggono le fonti.
--
-- `event_id` è l'identità di un evento del catalogo: `<fonte>:<chiave>` della
-- segnalazione tenuta da `deduplica` (la stessa coppia di `origins`); una
-- correzione su un'altra segnalazione dello stesso gruppo di doppioni vale per
-- lo stesso evento. Per ogni `(hazard_type, event_id, field)` vale la riga più
-- recente: un ritorno indietro è una correzione nuova verso il valore di prima. Solo in aggiunta,
-- niente UPDATE né DELETE: è il registro.
--
--   occurred_at   il momento dell'evento (timestamptz in ISO, in JSON)
--   istat_code    il comune (codice ISTAT in `comuni`)
--   duplicate_of  l'`event_id` di un altro evento: questo vi si fonde; null
--                 lo separa di nuovo
--   independent   true/false: la fonte dell'evento è o non è indipendente dalla
--                 taratura del motore (il filtro LIMEN_TRUTH_INDEPENDENT_ONLY)
--
-- Scrivono `limen_lab` (lab e lab-api: `limen lab correct-event`, MCP
-- `lab_correct_event`) e `limen_lab_agents` (l'AI del lab, più avanti). Leggono
-- tutti e due, perché costruiscono il catalogo; `limen` (core) è il proprietario.
--
-- Cambia il confine della 125, dove `limen_lab` non scriveva nessuna tabella
-- della verità perché un esperimento non riscrivesse il proprio metro. Qui la
-- scrive, ma solo in aggiunta e mai sulle fonti: chi corregge è l'operatore
-- (da lab-api, la strada di supervisione del #884) o l'AI del lab, non il codice
-- di misura, e ogni riga dice chi, quando, perché e il valore di prima.

CREATE TABLE IF NOT EXISTS event_corrections (
    id          bigserial   PRIMARY KEY,
    hazard_type hazard_type NOT NULL,
    event_id    text        NOT NULL CHECK (event_id <> ''),
    field       text        NOT NULL
        CHECK (field IN ('occurred_at', 'istat_code', 'duplicate_of', 'independent')),
    old_value   jsonb       NOT NULL,
    new_value   jsonb       NOT NULL,
    reason      text        NOT NULL CHECK (btrim(reason) <> ''),
    actor       text        NOT NULL CHECK (actor <> ''),
    at          timestamptz NOT NULL DEFAULT now(),
    -- Una riga fuori schema non deve arrivare a chi costruisce il catalogo.
    CONSTRAINT event_corrections_value_type CHECK (
        CASE field
            WHEN 'occurred_at' THEN jsonb_typeof(new_value) = 'string'
                AND jsonb_typeof(old_value) = 'string'
            WHEN 'istat_code' THEN jsonb_typeof(new_value) = 'string'
                AND jsonb_typeof(old_value) = 'string'
            WHEN 'duplicate_of' THEN jsonb_typeof(new_value) IN ('string', 'null')
                AND jsonb_typeof(old_value) IN ('string', 'null')
            WHEN 'independent' THEN jsonb_typeof(new_value) = 'boolean'
                AND jsonb_typeof(old_value) = 'boolean'
            ELSE false
        END
    )
);

CREATE INDEX IF NOT EXISTS event_corrections_event_idx
    ON event_corrections (hazard_type, event_id, field, at DESC, id DESC);

GRANT SELECT ON event_corrections TO limen_lab, limen_lab_agents;
-- `at` resta quello del database: chi scrive non sceglie l'ordine del registro.
GRANT INSERT (hazard_type, event_id, field, old_value, new_value, reason, actor)
    ON event_corrections TO limen_lab, limen_lab_agents;
GRANT USAGE ON SEQUENCE event_corrections_id_seq TO limen_lab, limen_lab_agents;
