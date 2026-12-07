-- Iscrizioni al bot Telegram per comune (#838, parte di #618).
--
-- Un'iscrizione non è un login: niente utenti, sessioni o password. Si tiene
-- il `chat_id` di Telegram e i codici ISTAT scelti, mai le coordinate (una
-- posizione condivisa serve solo a trovare il comune). `/stop` cancella la
-- riga della chat e, a cascata, le sue iscrizioni.

CREATE TABLE IF NOT EXISTS telegram_chats (
    chat_id        bigint      PRIMARY KEY,
    -- I pericoli di cui la chat vuole le allerte.
    hazards        text[]      NOT NULL DEFAULT ARRAY['landslide', 'flood', 'wildfire']::text[],
    -- Da «alto» in su, oppure solo «molto alto».
    min_level      text        NOT NULL DEFAULT 'High'
                               CHECK (min_level IN ('High', 'VeryHigh')),
    -- Previsioni e riepilogo giornaliero solo a chi li attiva.
    forecasts      boolean     NOT NULL DEFAULT false,
    daily_summary  boolean     NOT NULL DEFAULT false,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS telegram_subscriptions (
    chat_id     bigint      NOT NULL REFERENCES telegram_chats (chat_id) ON DELETE CASCADE,
    istat_code  text        NOT NULL REFERENCES comuni (istat_code) ON DELETE CASCADE,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (chat_id, istat_code)
);

-- Il canale parte dai comuni di un'allerta: la ricerca è per comune.
CREATE INDEX IF NOT EXISTS telegram_subscriptions_istat_idx
    ON telegram_subscriptions (istat_code);
