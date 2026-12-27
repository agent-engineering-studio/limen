#!/usr/bin/env bash
# Lo stack Limen in compose: un progetto (`limen`), una rete, i file e i profili
# decisi dal .env. È l'unico posto che li calcola: `make up|down|build|deploy`,
# nuovo_host.sh, load_static_data.sh e weather_profile.sh passano da qui.
#
#   scripts/stack.sh up         avvia tutto (attende l'API, poi `limen seed`)
#   scripts/stack.sh down       ferma tutto, volumi esclusi
#   scripts/stack.sh build      immagini: da GHCR con LIMEN_IMAGE_PREFIX, altrimenti costruite qui
#   scripts/stack.sh db         solo Postgres, finché non è sano (ripristino da zero, #306)
#   scripts/stack.sh compose …  docker compose sul progetto, es. `compose logs -f core`
#   scripts/stack.sh disco      il disco esterno dei dati, se c'è, è montato?
#   scripts/stack.sh args       le opzioni di compose (file, .env, progetto)
#
# Incluso (`. scripts/stack.sh`) non fa niente: definisce `compose`,
# `stack_args`, `stack_profiles` e LIMEN_COMPOSE ed esporta le variabili che i
# file compose interpolano. Non cambia la cartella né le opzioni della shell.
#
# Interruttori nel .env (o in env/*.env, scripts/env.sh):
#   LIMEN_IMAGE_PREFIX (+ LIMEN_IMAGE_TAG)  immagini da GHCR invece che costruite (#303)
#   LIMEN_DOMINIO                           reverse proxy Caddy e SPA statica (#306)
#   LIMEN_GEOSERVER=1                       GeoServer, solo per i WMS di PAI e IFFI (#426)
#   LIMEN_AGENTI=0                          senza il server MCP per Claude e gli altri agenti
#   LIMEN_IRENE=0                           niente IRENE (7 GB di memoria, 770 MB di pesi)
#   LIMEN_SENSORI_DIR                       core monta il certificato dell'ingestore (#252)
#   LIMEN_LAB_IMAGE_TAG (con il registro)   lab e lab-api seguono main (lab-updater)
#   LIMEN_DISCO_DATI                        disco esterno dei dati: senza, niente parte (#1070)
#   LIMEN_DOCKER_HOST                       il Docker di Limen, se non è quello di default (#1070)
# STACK_ROOT: il checkout dello stack (deploy.sh lo punta al worktree di produzione).
STACK_ROOT=${STACK_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}

# shellcheck source=env.sh
. "$(dirname "${BASH_SOURCE[0]}")/env.sh"
env_value() { env_leggi "$STACK_ROOT" "$1"; }

# Con un Docker suo (scripts/mac.sh) ogni comando va lì, anche con un altro
# contesto attivo: mai i container di Limen nel Docker di altri progetti.
docker_limen=$(env_value LIMEN_DOCKER_HOST)
[ -z "$docker_limen" ] || export DOCKER_HOST="$docker_limen"

# Montato davvero: scollegato, un disco può lasciare la sua cartella vuota, e i
# dati finirebbero sul disco interno.
controlla_disco() {
  local disco
  disco=$(env_value LIMEN_DISCO_DATI)
  [ -n "$disco" ] || return 0
  [ "$(df -P "$disco" 2>/dev/null | sed -n '2s/.*%  *//p')" != "$disco" ] || return 0
  echo "[disco] $disco non è montato: collegalo e rilancia. Non parte niente." >&2
  return 1
}

# Upstream postgis/postgis non ha arm64: su Apple Silicon l'immagine multi-arch.
if [ "$(uname -m)" = arm64 ]; then POSTGIS_BASE=${POSTGIS_BASE:-imresamu/postgis:16-3.5}; fi
export POSTGIS_BASE=${POSTGIS_BASE:-postgis/postgis:16-3.5}
# Le fotografie del sito stanno dove le cerca scripts/refresh.sh sull'host.
disco_dati=$(env_value LIMEN_DISCO_DATI)
[ -z "$disco_dati" ] || export LIMEN_FOTO_DIR="${disco_dati%/}/limen/demo"
unset disco_dati
# Il bootstrap GeoServer legge dati montati dall'host: gira con l'uid di chi li ha.
GEO_INIT_UID=$(id -u)
GEO_INIT_GID=$(id -g)
export GEO_INIT_UID GEO_INIT_GID
# lab-updater monta il repository allo stesso percorso (#866).
export LIMEN_REPO_DIR="$STACK_ROOT"

registry=$(env_value LIMEN_IMAGE_PREFIX)
domain=$(env_value LIMEN_DOMINIO)
# Senza registro le immagini sono costruite qui: il laboratorio usa il tag del
# deploy, mai `limen/api:latest` da Docker Hub.
[ -n "$registry" ] || export LIMEN_LAB_IMAGE_TAG=
# Dietro il proxy la SPA chiama API, tile e WMS sulla propria origine (#330).
if [ -n "$domain" ]; then
  # «localhost» vuol dire solo questa macchina: il proxy non esce sulla rete.
  [ "$domain" != localhost ] || [ -n "$(env_value LIMEN_PROXY_BIND)" ] || export LIMEN_PROXY_BIND=127.0.0.1
  [ -n "$(env_value VITE_API_URL)" ] || export VITE_API_URL=/
  [ -n "$(env_value VITE_TILESERV_URL)" ] || export VITE_TILESERV_URL=/tiles
  [ -n "$(env_value VITE_GEOSERVER_WMS_URL)" ] || export VITE_GEOSERVER_WMS_URL=/geoserver/ispra/wms
fi

# Meteo e IRENE stanno in ogni comando: un `up --remove-orphans` senza i loro
# file ne cancellerebbe i container (un profilo spento invece no).
d="$STACK_ROOT/infra/docker"
env_args "$STACK_ROOT"
stack_args=(${ENV_ARGS[@]+"${ENV_ARGS[@]}"})
stack_args+=(-f "$d/docker-compose.demo.yml" -f "$d/docker-compose.geoserver.yml"
             -f "$d/docker-compose.meteo.yml" -f "$d/docker-compose.irene.yml")
[ -z "$(env_value LIMEN_SENSORI_DIR)" ] || stack_args+=(-f "$d/docker-compose.sensori-worker.yml")
stack_args+=(-p limen)
unset d
export LIMEN_COMPOSE="${stack_args[*]}"

# Il profilo meteo è sempre acceso: senza l'istanza propria ogni sweep degrada.
stack_profiles=(--profile meteo)
[ "$(env_value LIMEN_GEOSERVER)" != 1 ] || stack_profiles+=(--profile geoserver)
if [ -n "$registry$domain$docker_limen" ]; then stack_profiles+=(--profile frontend-static); else stack_profiles+=(--profile frontend); fi
[ -z "$domain" ] || stack_profiles+=(--profile proxy)
# Sul Mac il server per Claude lo accende sempre mac.sh: senza il profilo `down` lo lascerebbe acceso.
[ "$(env_value LIMEN_AGENTI)" = 0 ] && [ -z "$docker_limen" ] || stack_profiles+=(--profile agenti)
# Le analisi satellitari: spente di base, chiedono i pesi e fino a 8 GB (docs/claude-mcp.md).
[ "$(env_value LIMEN_SATELLITE)" != 1 ] || stack_profiles+=(--profile satellite)
if [ -n "$registry" ] && [ -n "$(env_value LIMEN_LAB_IMAGE_TAG)" ]; then stack_profiles+=(--profile lab-follows-main); fi

compose() { docker compose "${stack_args[@]}" "${stack_profiles[@]}" "$@"; }

volumes() {
  # Volumi `external`, condivisi con il bootstrap GeoServer.
  for v in limen-geoserver-pgdata limen-geoserver-gsdata limen-idrogeo-cache limen-copernicus-ems-cache; do
    docker volume create "$v" >/dev/null
  done
  local data_root
  data_root=$(env_value DATA_ROOT)
  data_root=${data_root:-$(env_value LIMEN_DATA_ROOT)}
  data_root=${data_root:-$STACK_ROOT/data}
  mkdir -p "$data_root/ispra-idrogeo" "$data_root/copernicus-ems"
  # Senza, lo stack parte lo stesso: è `tool_export` che poi dice di non poter scrivere.
  mkdir -p "${LIMEN_FOTO_DIR:-$data_root/demo}" ||
    echo "[stack] non riesco a creare la cartella delle fotografie" >&2
}

wait_api() {
  for _ in $(seq 1 40); do
    compose exec -T api python -c \
      "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8080/ready', timeout=2).status==200 else 1)" \
      >/dev/null 2>&1 && return 0
    sleep 3
  done
  return 1
}

build() {
  if [ -n "$registry" ]; then
    [ -n "$(env_value LIMEN_IMAGE_TAG)" ] || { echo "[build] con LIMEN_IMAGE_PREFIX serve LIMEN_IMAGE_TAG (es. sha-7a8dd95)"; exit 1; }
    compose pull
  else
    compose build ${NOCACHE:+--no-cache}
    # Solo ciò che manca: `limen/api`, che il laboratorio usa senza `build:`, è già qui.
    compose pull --policy missing --ignore-buildable
  fi
}

[ "${BASH_SOURCE[0]}" = "$0" ] || return 0
set -euo pipefail

case "${1:-}" in up | build | db | compose | disco) controlla_disco || exit 1 ;; esac

case "${1:-}" in
  up)
    [[ "$(env_value DB__TILES_PASSWORD)" =~ ^[0-9a-f]{32,}$ ]] || {
      echo "[up] manca DB__TILES_PASSWORD nel .env: senza, la mappa resta senza tile (#269)."
      echo "     echo DB__TILES_PASSWORD=\$(openssl rand -hex 24) >> .env"; exit 1; }
    volumes
    [ -z "$registry" ] || build
    # --remove-orphans: il vecchio `limen-worker` farebbe girare ogni job due volte.
    compose up -d --remove-orphans $([ -n "$registry" ] && echo --no-build || echo --build)
    # IRENE si costruisce qui (la CI non la pubblica) e lo stack non dipende da lui.
    if [ "$(env_value LIMEN_IRENE)" != 0 ]; then
      compose --profile irene up -d --build irene \
        || echo "[up] IRENE non è partito: lo stack va avanti senza (LIMEN_IRENE=0 nel .env per non avviarlo)"
    fi
    echo "[up] aspetto l'API…"
    wait_api || { echo "[up] l'API non è pronta dopo due minuti: scripts/stack.sh compose logs api"; exit 1; }
    compose exec -T api limen seed
    echo "[up] pronto. API http://localhost:8080/docs, mappa http://localhost:5173 (o il dominio)."
    echo "     I fattori statici li carica limen-core in background; i download: scripts/load_static_data.sh"
    ;;
  down) compose --profile irene --profile satellite down ;;
  build) volumes; build ;;
  disco) ;;  # solo il controllo qui sopra
  db)
    [ -z "$registry" ] || compose pull postgres
    compose up -d $([ -n "$registry" ] && echo --no-build) postgres
    for _ in $(seq 1 60); do
      [ "$(docker inspect -f '{{.State.Health.Status}}' limen-postgres 2>/dev/null)" = healthy ] && exit 0
      sleep 3
    done
    echo "[db] Postgres non è diventato sano in 3 minuti"; exit 1
    ;;
  compose) shift; compose "$@" ;;
  args) echo "$LIMEN_COMPOSE" ;;
  *) sed -n '2,28p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
