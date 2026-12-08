-- 120 — il grafo di drenaggio fra le celle della griglia (#831).
--
-- Un arco per cella: verso la cella vicina (una delle otto) in cui l'acqua
-- scende, ricavato offline da `cell_static_factors.elevation_m` con un
-- riempimento delle depressioni (priority-flood) e la discesa più ripida
-- (D8) sulla superficie riempita. Dentro la regione e non oltre il confine,
-- come `quota_sul_fondo_m`: le celle sul bordo dell'AOI sono gli sbocchi.
-- Nessuna geometria: le distanze fra centroidi sono in EPSG:3035 e si
-- calcolano in Python, una volta, dal passo `flow_graph` del bootstrap
-- statico (`limen build-graph` per farlo a mano).
--
-- `downstream_cell_id` NULL = sbocco (bordo dell'AOI o mare). `outlet_cell_id`
-- è lo sbocco a cui la cella drena: il bacino, per un holdout per bacino.
-- `upstream_cells` conta le celle strettamente a monte (l'area contribuente
-- meno la cella stessa). `node_lon`/`node_lat` sono il nodo GloFAS a 0,1° più
-- vicino al centroide (lo stesso di `glofas_repo.nodo_della_cella`);
-- `node_channel` è la cella con l'area contribuente maggiore fra quelle dello
-- stesso nodo nell'AOI, cioè dove scorre il fiume di cui GloFAS dà la portata.
--
-- Solo misura: nessun motore lo legge, e nessun punteggio cambia.

CREATE TABLE IF NOT EXISTS cell_flow_graph (
    cell_id             text PRIMARY KEY REFERENCES grid_cells(id) ON DELETE CASCADE,
    aoi_id              text             NOT NULL REFERENCES aoi(id) ON DELETE CASCADE,
    downstream_cell_id  text,
    outlet_cell_id      text             NOT NULL,
    drop_m              double precision,
    distance_m          double precision,
    flow_length_m       double precision NOT NULL,
    upstream_cells      integer          NOT NULL CHECK (upstream_cells >= 0),
    node_lon            numeric(9,4)     NOT NULL,
    node_lat            numeric(9,4)     NOT NULL,
    node_channel        boolean          NOT NULL DEFAULT false,
    graph_version       integer          NOT NULL,
    built_at            timestamptz      NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS cell_flow_graph_aoi_idx ON cell_flow_graph (aoi_id);
CREATE INDEX IF NOT EXISTS cell_flow_graph_downstream_idx
    ON cell_flow_graph (downstream_cell_id) WHERE downstream_cell_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS cell_flow_graph_node_idx ON cell_flow_graph (node_lon, node_lat);

-- Il laboratorio misura (110 dà SELECT solo alle tabelle che c'erano allora).
GRANT SELECT ON cell_flow_graph TO limen_lab;
