#!/usr/bin/env bash
# La rete stradale e ferroviaria per il fattore di esposizione delle allerte
# (© OpenStreetMap, ODbL): l'estratto Geofabrik e i GeoPackage. Con
# scuole, ospedali e caserme, che si mostrano accanto al punteggio (#1127). Serve GDAL
# sull'host. Un altro paese: OSM_PBF_URL con un altro estratto. Idempotente.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=env.sh
. scripts/env.sh
data_root=$(env_leggi . DATA_ROOT)
OSM_DIR="${OSM_DIR:-${data_root:-$(pwd)/data}/osm}"
OSM_PBF_URL="${OSM_PBF_URL:-https://download.geofabrik.de/europe/italy-latest.osm.pbf}"
pbf="$OSM_DIR/$(basename "$OSM_PBF_URL")"
mkdir -p "$OSM_DIR"
[ -s "$pbf" ] || { curl -fSL -C - -o "$pbf.part" "$OSM_PBF_URL" && mv "$pbf.part" "$pbf"; }
[ -s "$OSM_DIR/osm_roads.gpkg" ] || ogr2ogr -f GPKG "$OSM_DIR/osm_roads.gpkg" "$pbf" lines \
  -where "highway IN ('motorway','trunk','primary','secondary')"
[ -s "$OSM_DIR/osm_rails.gpkg" ] || ogr2ogr -f GPKG "$OSM_DIR/osm_rails.gpkg" "$pbf" lines \
  -where "railway = 'rail'"
if [ ! -s "$OSM_DIR/osm_edifici.gpkg" ]; then
  # Due strati, come `limen fetch-static`: nei punti `amenity` sta in other_tags.
  parziale="$OSM_DIR/osm_edifici.gpkg.part.gpkg"
  rm -f "$parziale"
  ogr2ogr -f GPKG "$parziale" "$pbf" multipolygons -nln aree \
    -select osm_id,osm_way_id,name,amenity \
    -where "amenity IN ('school','hospital','fire_station')"
  ogr2ogr -f GPKG -update "$parziale" "$pbf" points -nln punti \
    -select osm_id,name,other_tags \
    -where "other_tags LIKE '%\"amenity\"=>\"school\"%' OR other_tags LIKE '%\"amenity\"=>\"hospital\"%' OR other_tags LIKE '%\"amenity\"=>\"fire_station\"%'"
  mv "$parziale" "$OSM_DIR/osm_edifici.gpkg"
fi
echo "LIMEN_OSM_EDIFICI=$OSM_DIR/osm_edifici.gpkg nel .env;"
echo "LIMEN_OSM_ROADS=$OSM_DIR/osm_roads.gpkg e LIMEN_OSM_RAILWAYS=$OSM_DIR/osm_rails.gpkg nel .env,"
echo "poi scripts/load_static_data.sh carica la rete e le distanze per cella."
