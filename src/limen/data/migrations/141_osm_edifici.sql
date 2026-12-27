-- 141 — scuole, ospedali e caserme dei vigili del fuoco da OpenStreetMap (#1127).
--
-- © OpenStreetMap contributors, ODbL. Solo valori di OSM: niente classi né
-- punteggi, che derivano anche da ISPRA (CC BY-SA) e non si mescolano nello
-- stesso archivio. L'incrocio con `latest_risk` si fa alla lettura.
--
-- È un'informazione accanto al punteggio: nessun motore, priorità o allerta
-- la legge. Una tabella sua e non `osm_infrastructure`, che accetta solo linee
-- ed entra nell'esposizione degli avvisi.
--
-- `dataset_version_id` dice quale file c'è **qui dentro**: il registro può
-- nominare un file che questa tabella non ha più (svuotata a mano, o
-- ripristinata senza `limen`).
--
-- Nessun GRANT a `limen_tiles`.

CREATE TABLE IF NOT EXISTS osm_edifici (
    osm_type            text NOT NULL CHECK (osm_type IN ('node', 'way', 'relation')),
    osm_id              bigint NOT NULL,
    kind                text NOT NULL CHECK (kind IN ('school', 'hospital', 'fire_station')),
    name                text,
    geom                geometry(Point, 4326) NOT NULL,
    dataset_version_id  bigint REFERENCES dataset_versions (id) ON DELETE SET NULL,
    caricato            timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (osm_type, osm_id)
);

CREATE INDEX IF NOT EXISTS osm_edifici_geom_gix ON osm_edifici USING gist (geom);
