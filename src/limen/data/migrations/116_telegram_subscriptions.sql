-- Iscrizioni al bot Telegram per comune (#838, parte di #618).
--
-- Un'iscrizione non è un login: niente utenti, sessioni o password. Si tiene
-- il `chat_id` di Telegram e i codici ISTAT scelti, mai le coordinate (una
-- posizione condivisa serve solo a trovare il comune). `/stop` cancella la
-- riga della chat e, a cascata, iscrizioni, messaggi in uscita e consegne.
-- Nessun GRANT a `limen_tiles` né a `limen_lab`: `chat_id` è un dato personale.

CREATE TABLE IF NOT EXISTS telegram_chats (
    chat_id        bigint        PRIMARY KEY,
    -- I pericoli di cui la chat vuole le allerte.
    hazards        hazard_type[] NOT NULL
                                 DEFAULT ARRAY['landslide', 'flood', 'wildfire']::hazard_type[],
    -- Da «alto» in su, oppure solo «molto alto».
    min_level      text          NOT NULL DEFAULT 'High'
                                 CHECK (min_level IN ('High', 'VeryHigh')),
    -- Previsioni e riepilogo giornaliero solo a chi li attiva.
    forecasts      boolean       NOT NULL DEFAULT false,
    daily_summary  boolean       NOT NULL DEFAULT false,
    created_at     timestamptz   NOT NULL DEFAULT now(),
    updated_at     timestamptz   NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS telegram_subscriptions (
    chat_id     bigint      NOT NULL REFERENCES telegram_chats (chat_id) ON DELETE CASCADE,
    istat_code  text        NOT NULL REFERENCES comuni (istat_code) ON DELETE CASCADE,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (chat_id, istat_code)
);

-- Le allerte partono dai comuni: la ricerca è per comune.
CREATE INDEX IF NOT EXISTS telegram_subscriptions_istat_idx
    ON telegram_subscriptions (istat_code);

-- I messaggi da spedire. Lo sweep li scrive (una riga, niente rete) e il bot
-- nel worker li spedisce al ritmo di Telegram: un Telegram lento non ferma
-- il ciclo orario.
CREATE TABLE IF NOT EXISTS telegram_outbox (
    id          bigserial   PRIMARY KEY,
    chat_id     bigint      NOT NULL REFERENCES telegram_chats (chat_id) ON DELETE CASCADE,
    text        text        NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    sent_at     timestamptz,
    attempts    integer     NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    last_error  text
);
CREATE INDEX IF NOT EXISTS telegram_outbox_pending_idx
    ON telegram_outbox (id) WHERE sent_at IS NULL;

-- Che cosa ogni messaggio dice a quella chat: la dedup per chat, comune e
-- pericolo. Un comune che sale di classe dentro la finestra riparte; uno che
-- resta alla stessa classe no.
CREATE TABLE IF NOT EXISTS telegram_deliveries (
    outbox_id   bigint      NOT NULL REFERENCES telegram_outbox (id) ON DELETE CASCADE,
    chat_id     bigint      NOT NULL REFERENCES telegram_chats (chat_id) ON DELETE CASCADE,
    istat_code  text        NOT NULL,
    hazard_type hazard_type NOT NULL,
    level       text        NOT NULL CHECK (level IN ('High', 'VeryHigh')),
    -- Un'allerta e una previsione sullo stesso comune non si sopprimono a vicenda.
    kind        text        NOT NULL DEFAULT 'alert'
                            CHECK (kind IN ('alert', 'forecast', 'summary')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (outbox_id, istat_code)
);
CREATE INDEX IF NOT EXISTS telegram_deliveries_dedup_idx
    ON telegram_deliveries (chat_id, istat_code, hazard_type, kind, created_at);
