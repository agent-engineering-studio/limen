#!/usr/bin/env bash
# I dati di una macchina nuova, con uv sull'host: migrazioni, AOI e griglia,
# eventi (frane da ITALICA, alluvioni da Copernicus EMS), i layer statici per
# cella, i comuni e la calibrazione. Idempotente: si può rilanciare.
# I fattori statici passano da load_static_data.sh, l'unico posto che ne
# descrive la sequenza (#101). Copernicus EMS giù non ferma l'init: il passo
# notturno ems_alluvioni riprova.
set -euo pipefail
cd "$(dirname "$0")/.."
UV="${UV:-uv}"
"$UV" run limen migrate
"$UV" run limen seed
"$UV" run limen ingest-events
"$UV" run limen ingest-events --hazard flood || echo "[init] Copernicus EMS non ha risposto: il passo notturno riprova"
scripts/load_static_data.sh
# Dopo i layer: legge i confini ISTAT che hanno caricato. Senza, niente mappa
# né allerta per comune.
"$UV" run limen seed-municipalities
"$UV" run limen calibrate
