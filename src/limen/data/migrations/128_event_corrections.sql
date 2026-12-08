-- 128 — le correzioni del catalogo della verità, con il loro registro (#884, §2-ter).
--
-- Una correzione non riscrive le fonti: `verifiche_eventi`, `landslide_events`
-- e le altre tabelle restano come sono arrivate. Questa tabella è uno strato
-- sopra il catalogo che costruisce `core/truth_quality.build_catalogue`, e ogni
-- misura successiva (catalogo-verita, benchmark, prospective-shadow,
-- active-health, tune-alert-rule) la legge con le segnalazioni.
--
-- `event_id` è l'identità di un evento del catalogo: `<fonte>:<chiave>` della
-- segnalazione tenuta da `deduplica` (la stessa coppia di `origins`). Per ogni
-- `(hazard_type, event_id, field)` vale la riga più recente: un ritorno
-- indietro è una correzione nuova verso il valore di prima. Solo in aggiunta,
-- niente UPDATE né DELETE: è il registro.
--
--   occurred_at   il momento dell'evento (timestamptz in ISO, in JSON)
--   istat_code    il comune (codice ISTAT in `comuni`)
--   duplicate_of  l'`event_id` di un altro evento: questo vi si fonde; null
--                 lo separa di nuovo
--   independent   true: l'evento fa episodio da solo; false: la regola normale
--
-- Scrivono `limen_lab` (lab e lab-api: `limen lab correct-event`, MCP
-- `lab_correct_event`) e `limen_lab_agents` (l'AI del lab, più avanti). Leggono
-- tutti e due, perché costruiscono il catalogo; `limen` (core) è il proprietario.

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
    at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS event_corrections_event_idx
    ON event_corrections (hazard_type, event_id, field, at DESC, id DESC);

GRANT SELECT ON event_corrections TO limen_lab, limen_lab_agents;
-- `at` resta quello del database: chi scrive non sceglie l'ordine del registro.
GRANT INSERT (hazard_type, event_id, field, old_value, new_value, reason, actor)
    ON event_corrections TO limen_lab, limen_lab_agents;
GRANT USAGE ON SEQUENCE event_corrections_id_seq TO limen_lab, limen_lab_agents;
