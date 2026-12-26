-- 139 — l'archivio dei bollettini DPC, uno per emissione (#1058).
--
-- `dpc_allerte` (063) tiene una riga per giorno e zona: il bollettino di oggi
-- sostituisce quello di ieri che parlava di oggi. Per sapere che cosa si sapeva
-- **prima** di un evento serve proprio quello di ieri, quindi qui ogni
-- bollettino resta com'è uscito. `dpc_allerte` non cambia: serve alla mappa.
--
-- `letto` è falso per un bollettino uscito ma non scaricato: resta scritto, o il
-- penultimo del giorno passerebbe per l'ultimo.
--
-- Le forme delle zone sono quasi sempre le stesse da un giorno all'altro: stanno
-- una volta sola, con la loro impronta come chiave. L'impronta sta anche nella
-- chiave delle righe: se due zone avessero lo stesso nome, resterebbero due righe.

CREATE TABLE IF NOT EXISTS dpc_bollettini (
    nome      text        PRIMARY KEY,
    emesso    timestamptz NOT NULL,
    letto     boolean     NOT NULL DEFAULT false,
    importato timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS dpc_bollettini_emesso_idx ON dpc_bollettini (emesso);

CREATE TABLE IF NOT EXISTS dpc_zone_forme (
    impronta text PRIMARY KEY CHECK (impronta ~ '^[0-9a-f]{64}$'),
    geom     geometry(MultiPolygon, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS dpc_zone_forme_geom_gix ON dpc_zone_forme USING gist (geom);

CREATE TABLE IF NOT EXISTS dpc_bollettini_zone (
    bollettino    text     NOT NULL REFERENCES dpc_bollettini (nome) ON DELETE CASCADE,
    valido        date     NOT NULL,
    zona          text     NOT NULL,
    impronta      text     NOT NULL REFERENCES dpc_zone_forme (impronta),
    livello       smallint NOT NULL CHECK (livello BETWEEN 0 AND 3),
    idrogeologico smallint NOT NULL CHECK (idrogeologico BETWEEN 0 AND 3),
    idraulico     smallint NOT NULL CHECK (idraulico BETWEEN 0 AND 3),
    temporali     smallint NOT NULL CHECK (temporali BETWEEN 0 AND 3),
    PRIMARY KEY (bollettino, valido, zona, impronta)
);

COMMENT ON TABLE dpc_bollettini IS
    'I bollettini di criticità DPC (CC BY 4.0), uno per emissione: non si sovrascrivono.';

GRANT SELECT ON dpc_bollettini, dpc_zone_forme, dpc_bollettini_zone
    TO limen_lab, limen_lab_agents;
