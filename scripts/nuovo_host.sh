#!/usr/bin/env bash
# Limen su un server nuovo (#306, epic #308). Rieseguibile: ogni passo controlla
# cosa c'è già e salta il lavoro fatto.
#
#   ./scripts/nuovo_host.sh --controlla    solo i prerequisiti, non tocca niente
#   ./scripts/nuovo_host.sh --ripristina   dal backup notturno (#304): stato, poi lo stack
#   ./scripts/nuovo_host.sh --da-zero      stack nuovo: seed, eventi, calibrazione, FWI
#   ./scripts/nuovo_host.sh --solo-stack   stack, seed e download in coda (lo usa installa.sh)
#
# Prima: Docker, il repository, e un .env (cp .env.example .env, poi almeno
# DATA_ROOT; per --ripristina anche le BACKUP__*). I comandi `limen`
# girano nel container di limen-core: sull'host serve solo Docker.
#
# Variabili:
#   NUOVO_HOST_DISCO_GB      spazio libero minimo sotto DATA_ROOT (80, 50 se il modello del terreno c'è già)
#   NUOVO_HOST_FSYNC_MS_MAX  latenza massima di una scrittura sincrona (20)
#   NUOVO_HOST_URL_PUBBLICO  l'URL pubblico (PUBBLICO__URL) senza chiederlo
set -euo pipefail

cd "$(dirname "$0")/.."
DISCO_GB="${NUOVO_HOST_DISCO_GB:-}"
FSYNC_MS_MAX="${NUOVO_HOST_FSYNC_MS_MAX:-20}"
MODO="${1:-}"

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
ok() { printf '  [ok]    %s\n' "$*"; }
no() { printf '  [NO]    %s\n' "$*" >&2; }
stop() { no "$*"; exit 1; }

case "$MODO" in
  --controlla | --ripristina | --da-zero | --solo-stack) ;;
  *) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
esac

# --- 1. Prerequisiti ----------------------------------------------------------
say "prerequisiti"
# Il Docker di Limen, se ne ha uno suo (scripts/mac.sh): lo stesso di stack.sh.
# shellcheck source=env.sh
. scripts/env.sh
docker_limen="$(env_leggi . LIMEN_DOCKER_HOST)"
[ -z "$docker_limen" ] || export DOCKER_HOST="$docker_limen"
# Prima di creare cartelle: su un disco scollegato finirebbero su quello interno.
scripts/stack.sh disco || exit 1
command -v docker >/dev/null || stop "manca Docker"
docker info >/dev/null 2>&1 || stop "Docker non risponde (servizio fermo, o utente fuori dal gruppo docker)"
ok "Docker $(docker version --format '{{.Server.Version}}')"
docker compose version >/dev/null 2>&1 || stop "manca il plugin compose v2 (docker compose)"
ok "Compose $(docker compose version --short)"

[ -f .env ] || stop "manca .env: cp .env.example .env, poi almeno DATA_ROOT"
# Le variabili che servono qui si chiedono a compose, già risolte come lui le
# risolverà per i bind mount: virgolette, riferimenti (${HOME}/limen,
# ${DATA_ROOT}/datasets) e precedenza dell'ambiente sul file. Un lettore
# a mano sbagliava un caso dopo l'altro (Codex, #314), e con `. ./.env` la
# shell rovinava i valori JSON. Niente si esporta: compose e `limen` il .env
# lo leggono da soli.
env_args .
AMBIENTE="$(docker compose "${ENV_ARGS[@]}" -f infra/docker/docker-compose.demo.yml config --environment)" ||
  stop "compose non riesce a leggere il .env: docker compose ${ENV_ARGS[*]} -f infra/docker/docker-compose.demo.yml config"
dotenv() {  # dotenv NOME: il valore che compose userà
  # Una chiave assente è «usa il default», non un errore: con pipefail il
  # grep a vuoto fermerebbe lo script (Codex, #335).
  printf '%s' "$AMBIENTE" | { grep -E "^$1=" || true; } | tail -n 1 | cut -d= -f2-
}
for nome in DATA_ROOT LIMEN_DATA_ROOT LIMEN_DATASETS_DIR LIMEN_REPORTS_HOST_DIR LIMEN_MLRUNS_DIR \
  LIMEN_SENSORI_DIR BACKUP__BUCKET BACKUP__ROOT SCHEDULER__NIGHTLY_HOUR_UTC POSTGIS_BASE; do
  printf -v "$nome" '%s' "$(dotenv "$nome")"
done
RADICE="${DATA_ROOT:-${LIMEN_DATA_ROOT:-$(pwd)/data}}"
case "$RADICE" in
  /*) ok "DATA_ROOT=$RADICE" ;;
  *) stop "DATA_ROOT deve essere assoluta (compose e Makefile la risolvono da cartelle diverse)" ;;
esac
# Un segreto nel .env: se la riga manca o è vuota lo genera, se ha un valore
# lo lascia com'è — anche non esadecimale (virgolette, base64 scelto a mano):
# rigenerare la password di pg_tileserv la scollerebbe dal ruolo nel database.
# La riga vuota di .env.example si sostituisce, non si duplica: compose legge
# il file, e una riga vuota nell'ambiente vincerebbe (Codex, #314). Si
# riscrive lo stesso file (`cat >`), non lo si sostituisce: un `mv` gli
# darebbe i permessi dell'umask, e un .env a 0600 con le chiavi API diventerebbe
# leggibile da tutti. Niente `sed -i`: GNU e BSD (macOS) non lo accettano uguale.
segreto() {  # segreto NOME "commento per la riga aggiunta"
  local nome="$1" commento="$2" valore
  if [[ "$(env_leggi . "$nome")" =~ ^[0-9a-f]{32,}$ ]]; then
    ok "$nome presente"
    return
  fi
  if [ -n "$(env_leggi . "$nome")" ]; then
    no "$nome nel .env non è esadecimale: la lascio com'è"
    return
  fi
  if [ "$MODO" = "--controlla" ]; then
    no "manca $nome: le altre modalità la generano"
    return
  fi
  [ -z "${!nome:-}" ] || stop "$nome nell'ambiente non è valida: toglila (unset) e rilancia"
  valore="$(openssl rand -hex 24)"
  if grep -q "^$nome=" .env; then
    (
      umask 077
      awk -v n="$nome" -v v="$valore" 'index($0, n "=") == 1 { print n "=" v; next } { print }' \
        .env >.env.nuovo
    ) && cat .env.nuovo >.env
    rm -f .env.nuovo
  else
    printf '\n# %s\n%s=%s\n' "$commento" "$nome" "$valore" >>.env
  fi
  ok "$nome generata nel .env"
}
segreto DB__TILES_PASSWORD "Generata da nuovo_host.sh (#269): la password del ruolo di pg_tileserv."
segreto DB__LAB_PASSWORD "Generata da nuovo_host.sh (#873): la password del ruolo del laboratorio."
segreto DB__LAB_AGENTS_PASSWORD "Generata da nuovo_host.sh (125): la password del ruolo di lab-agents."
segreto INSTALLAZIONE__TOKEN \
  "Generato da nuovo_host.sh (#403): il token delle azioni della pagina di installazione."

# L'indirizzo pubblico dell'installazione (#517): da qui Limen ricava broker e
# webhook dei sensori. Si chiede una volta; vuoto è una risposta valida, e
# vuol dire che i sensori su questa installazione non si offrono.
if env_ha . PUBBLICO__URL; then
  url="$(dotenv PUBBLICO__URL)"
  ok "PUBBLICO__URL=${url:-(vuoto: niente sensori)}"
elif [ "$MODO" = "--controlla" ]; then
  no "manca PUBBLICO__URL: le altre modalità la chiedono (vuota = niente sensori)"
else
  dominio="$(dotenv LIMEN_DOMINIO)"
  proposta=""
  case "$dominio" in "" | localhost) ;; *) proposta="https://$dominio" ;; esac
  if [ -n "${NUOVO_HOST_URL_PUBBLICO+x}" ]; then
    url="$NUOVO_HOST_URL_PUBBLICO"
  elif [ -t 0 ]; then
    printf '  URL pubblico di questa installazione, es. https://limen.example.org\n'
    printf '  (Invio per %s; «-» per lasciarlo vuoto): ' "${proposta:-lasciarlo vuoto}"
    read -r url || url=""
    [ -n "$url" ] || url="$proposta"
    [ "$url" != "-" ] || url=""
  else
    url="$proposta"
  fi
  case "$url" in "" | https://*) ;; *) stop "PUBBLICO__URL deve cominciare con https://: $url" ;; esac
  printf '\n# Chiesto da nuovo_host.sh (#517): vuoto = i sensori non si offrono.\nPUBBLICO__URL=%s\n' \
    "$url" >>.env
  ok "PUBBLICO__URL=${url:-(vuoto: niente sensori)}"
fi

# Lo spazio dove andranno i dati: la radice, o la cartella più vicina che esiste.
dove="$RADICE"
while [ ! -d "$dove" ]; do dove="$(dirname "$dove")"; done
# Il modello del terreno è un file solo per tutta l'Italia: 34 GB.
[ -n "$DISCO_GB" ] || { [ -f "$RADICE/geoserver/dtm/HRDTM5m_v1.3.tif" ] && DISCO_GB=50 || DISCO_GB=80; }
liberi_gb=$(($(df -Pk "$dove" | awk 'NR==2 {print $4}') / 1024 / 1024))
[ "$liberi_gb" -ge "$DISCO_GB" ] || stop "solo ${liberi_gb} GB liberi in $dove (minimo ${DISCO_GB}: NUOVO_HOST_DISCO_GB)"
ok "${liberi_gb} GB liberi in $dove"

# La latenza delle scritture sincrone dove Docker tiene i volumi, cioè dove
# starà Postgres. Su questo progetto un disco a ~1 s per fsync ha fatto
# andare in timeout l'initdb e ogni test d'integrazione (sdb, 2026-10-15):
# meglio fermarsi qui che scoprirlo con il database a metà.
say "latenza di fsync del disco dei volumi Docker"
docker volume create limen-prova-fsync >/dev/null
trap 'docker volume rm -f limen-prova-fsync >/dev/null 2>&1 || true' EXIT
# pg_test_fsync, dall'immagine che lo stack usa comunque: fdatasync è il
# metodo di default di PostgreSQL su Linux.
# La stessa immagine che sceglie il Makefile: postgis/postgis non ha la
# variante arm64 (Codex, #314).
if [ -z "${POSTGIS_BASE:-}" ]; then
  case "$(uname -m)" in
    arm64 | aarch64) POSTGIS_BASE=imresamu/postgis:16-3.5 ;;
    *) POSTGIS_BASE=postgis/postgis:16-3.5 ;;
  esac
fi
us=$(docker run --rm -v limen-prova-fsync:/p "$POSTGIS_BASE" \
  pg_test_fsync -f /p/t -s 1 2>/dev/null | awk '$1 == "fdatasync" && !v {v = $(NF-1)} END {print v}')
docker volume rm -f limen-prova-fsync >/dev/null
trap - EXIT
[ -n "$us" ] || stop "pg_test_fsync non ha risposto: non so quanto è lento il disco"
ms="$((us / 1000)).$(printf '%03d' $((us % 1000)))"
[ "$us" -le $((FSYNC_MS_MAX * 1000)) ] || stop "${ms} ms per scrittura sincrona (massimo ${FSYNC_MS_MAX}: NUOVO_HOST_FSYNC_MS_MAX). Postgres su questo disco andrà in timeout."
ok "${ms} ms per scrittura sincrona"

if [ "$MODO" = "--controlla" ]; then
  say "prerequisiti a posto: nessuna modifica fatta"
  exit 0
fi

# --- 2. Struttura sotto la radice (#302) --------------------------------------
say "cartelle sotto $RADICE"
for d in datasets reports mlruns models geoserver osm sealing radar; do
  mkdir -p "$RADICE/$d"
done
ok "datasets reports mlruns models geoserver osm sealing radar"

# API e worker girano come l'utente `limen` dell'immagine, non come chi lancia
# lo script: le cartelle che scrivono (cataloghi, report, artefatti MLflow)
# devono essere sue, o ingest, calibrazione, sync EGMS e ripristino falliscono su
# "Permission denied" (Codex, #314). L'uid si chiede all'immagine; il chown
# lo fa un container, così sull'host non serve sudo.
say "proprietario delle cartelle scritte dai container"
scripts/stack.sh build
# Il nome dell'immagine come lo scrive il compose: con le immagini di GHCR
# (#303) `limen/api:0.1` non esiste, e il primo server nuovo si fermava qui
# (prova su host pulito, #307).
prefisso="$(dotenv LIMEN_IMAGE_PREFIX)"
tag="$(dotenv LIMEN_IMAGE_TAG)"
immagine_api="${prefisso:-limen/}api:${tag:-0.1}"
uid=$(docker run --rm --entrypoint id "$immagine_api" -u)
gid=$(docker run --rm --entrypoint id "$immagine_api" -g)
scritte=(
  "${LIMEN_DATASETS_DIR:-$RADICE/datasets}"
  "${LIMEN_REPORTS_HOST_DIR:-$RADICE/reports}"
  "${LIMEN_MLRUNS_DIR:-$RADICE/mlruns}"
  "$RADICE/oggetti"
)
# La cartella la crea il container del `-v` se manca, non un `mkdir` sull'host:
# sotto una radice di root (/srv/data/limen-*) l'utente che lancia lo script
# non può crearla, e con `set -e` lo script si fermava qui.
for d in "${scritte[@]}"; do
  docker run --rm -v "$d:/d" alpine chown -R "$uid:$gid" /d
done
ok "limen ($uid:$gid): ${scritte[*]}"

# Le tile EGMS le scrivono in due: `limen` dell'immagine (api e core, sync e
# segnaposto del mare) e chi lancia `scripts/load_static_data.sh`, il cui container gira
# con l'uid dell'host. Proprietario l'utente dell'host, gruppo quello
# dell'immagine, setgid: i file nuovi restano del gruppo e tutti e due
# scrivono, senza group_add nel compose.
# Lo stesso vale per le cartelle in cui il worker scarica i dati statici
# (#402) e in cui `scripts/load_static_data.sh` scarica dall'host.
condivise=(
  "$RADICE/egms-client"
  "$(dotenv GEOSERVER_SHAPEFILE_DIR)"
  "$RADICE/sealing"
  "$RADICE/osm"
  "$RADICE/demo"
)
[ -n "${condivise[1]}" ] || condivise[1]="$RADICE/geoserver"
for d in "${condivise[@]}"; do
  docker run --rm -v "$d:/d" alpine sh -c \
    "chown -R $(id -u):$gid /d && chmod -R g+rwX /d && find /d -type d -exec chmod g+s {} +"
done
# La radice stessa: il worker ci scrive static-manifest.json.
docker run --rm -v "$RADICE:/d" alpine sh -c "chgrp $gid /d && chmod g+rwx,g+s /d"
ok "condivise con limen-core ($(id -u):$gid, setgid): ${condivise[*]} e la radice"

# --- 3. Stato ------------------------------------------------------------------
if [ "$MODO" = "--ripristina" ]; then
  # Prima solo il database, vuoto; poi lo stato; poi il resto dello stack, che
  # applica le migrazioni più nuove del backup e dà le password ai ruoli.
  say "ripristino dal backup (#304)"
  [ -n "${BACKUP__BUCKET:-}${BACKUP__ROOT:-}" ] || stop "manca BACKUP__BUCKET nel .env"
  if [ -n "${LIMEN_SENSORI_DIR:-}" ]; then
    # Prima del worker del ripristino, che monta sensori/client: se manca,
    # Docker la crea come root, e poi né restore-ca né sensori-ca-init ci
    # possono scrivere (Codex, #314). `restore-ca` accetta una ca/ vuota.
    mkdir -p "$LIMEN_SENSORI_DIR"/{ca,broker,client,data}
    ok "cartelle dei sensori in $LIMEN_SENSORI_DIR, dell'operatore"
  fi
  scripts/stack.sh db
  scripts/stack.sh compose stop api core mcp pg_tileserv
  scripts/stack.sh compose run --rm --no-deps core limen restore --confirm
  ok "stato ripristinato"
  if [ -n "${LIMEN_SENSORI_DIR:-}" ] && [ ! -s "$LIMEN_SENSORI_DIR/ca/ca.key" ]; then
    say "CA dei sensori (#304)"
    if command -v uv >/dev/null; then
      uv run limen sensor restore-ca --dir "$LIMEN_SENSORI_DIR"
      scripts/sensori_ca.sh init
      ok "CA ripristinata, credenziali di broker e ingestore rifatte"
    else
      no "per la CA serve la CLI sull'host (la chiave non entra nei container): uv run limen sensor restore-ca --dir \"$LIMEN_SENSORI_DIR\", poi scripts/sensori_ca.sh init"
    fi
  fi
fi

# Una richiesta esplicita di meteo autonomous va verificata prima di avviare
# il worker: il vecchio profilo (anche public) non deve servire uno sweep nel
# frattempo. Il canary usa un container usa-e-getta sulla rete dello stack,
# senza dipendere da uv sull'host o avviare lo scheduler. Anche un profilo
# autonomous già presente va ricontrollato quando l'operatore lo richiede.
if [ "$MODO" = "--solo-stack" ] && [ "${LIMEN_WEATHER_PROFILE:-}" = autonomous ]; then
  say "Open-Meteo locale e canary prima dello stack"
  scripts/stack.sh compose up -d --no-deps openmeteo openmeteo-sync-ifs openmeteo-sync-icon ||
    stop "Open-Meteo locale non è partito: guarda sopra, poi rilancia"
  LIMEN_WEATHER_PREFLIGHT=1 WEATHER_RECREATE=0 scripts/weather_profile.sh autonomous ||
    stop "canary non passato: profilo meteo autonomous non attivato. Lo stack non è stato avviato da questo comando; correggi la sorgente e rilancia installa.sh --meteo autonomous"
fi

# Lo stack è obbligatorio: se non parte, lo script si ferma (Codex, #314).
# I dati statici no: senza i fattori per cella restano quelli del backup o
# vuoti, che è un degrado. Senza uv sull'host girano nel container del worker.
say "stack (make up)"
scripts/stack.sh up || stop "lo stack non è partito: guarda sopra"
ok "API pronta, seed fatto"
limen() { docker exec limen-core limen "$@"; }

# Da zero, i fattori per cella vengono prima dallo snapshot statico (#305):
# minuti invece di ore, e senza i raster. Senza snapshot, o con uno di
# un'altra migrazione o griglia, si prosegue con il bootstrap; con le impronte
# dello snapshot il bootstrap salta i passi le cui sorgenti sono le stesse.
# Con LIMEN_PACCHETTO_URL (il manifest.json di una release, #406) i fattori
# vengono dal pacchetto pubblico invece che dallo snapshot sullo store.
if [ "$MODO" = "--da-zero" ]; then
  pacchetto="$(dotenv LIMEN_PACCHETTO_URL)"
  if [ -n "$pacchetto" ]; then
    say "pacchetto rapido (limen static-snapshot import --from-url)"
    if limen static-snapshot import --from-url "$pacchetto"; then
      ok "fattori per cella dal pacchetto: poi bootstrap (litologia) e calibrate"
    else
      no "pacchetto non importato (guarda sopra): restano i dati statici"
    fi
  else
    say "snapshot statico (limen static-snapshot import)"
    if limen static-snapshot import; then
      ok "fattori per cella dallo snapshot"
    else
      no "snapshot statico non importato (guarda sopra): restano i dati statici"
    fi
  fi
fi

if [ "$MODO" = "--solo-stack" ]; then
  case "$(dotenv BACKUP__ENDPOINT_URL)" in
    http://minio:*)
      say "MinIO locale per il backup"
      { docker compose "${ENV_ARGS[@]}" -f infra/docker/docker-compose.backup.yml --profile backup up -d --wait minio &&
        docker compose "${ENV_ARGS[@]}" -f infra/docker/docker-compose.backup.yml --profile backup run --rm minio-init; } || stop "MinIO del backup non è partito: guarda sopra, poi rilancia"
      ;;
  esac
  # Solo ciò che manca: su un'installazione già piena non scarica niente.
  say "dati del territorio: li scarica limen-core, in sottofondo"
  limen data download --missing || no "download non accodati: chiedili dalla pagina di installazione"
else
  say "dati statici (scripts/load_static_data.sh)"
  scripts/load_static_data.sh || no "dati statici incompleti: guarda sopra, poi scripts/load_static_data.sh"
fi

if [ "$MODO" = "--da-zero" ]; then
  say "eventi, calibrazione e catena FWI (in limen-core)"
  limen ingest-events || no "ingest-events: riprova più tardi, è idempotente"
  limen ingest-events --hazard flood || no "ingest-events --hazard flood: riprova più tardi, è idempotente; il passo notturno lo rifà"
  limen seed-municipalities || no "seed-municipalities: senza, niente mappa né allerta per comune; riprova"
  limen calibrate || no "calibrate: riprova dopo i dati statici"
  # La catena FWI parte da ERA5: un mese di spin-up prima che l'incendio
  # abbia numeri stabili. Con un backup c'è già (fwi_state).
  limen fwi-backfill || no "fwi-backfill: riprova più tardi, è idempotente"
fi

# --- 4. Verifica --------------------------------------------------------------
say "verifica"
esito=0
limen data-status || { no "limen data-status non ha risposto"; esito=1; }
limen jobs || { no "limen jobs non ha risposto"; esito=1; }
[ "$esito" = 0 ] || stop "verifica non riuscita: lo stack non risponde come dovrebbe"
cat <<FINE

Fatto. Cosa si riempie da sé, e quando:
  - i dati del territorio, se mancano: li scarica limen-core, può durare ore;
  - la mappa: ogni ora, più precisa quando quei dati ci sono tutti;
  - la previsione per cella: alle 02, 08, 14, 20 :20 UTC;
  - il backup notturno: alle ${SCHEDULER__NIGHTLY_HOUR_UTC:-2}:00 UTC, se BACKUP__BUCKET è impostato;
  - i riferimenti GloFAS: una quota di nodi ogni notte, settimane per tutti.
Il reverse proxy e i certificati: docs/manual.md, «Installing on a server».
FINE

# La pagina di installazione (#404): lo stato dei dati, e i download con il
# token. Il token sta dopo il `#`: il browser non lo manda al server, e la
# pagina lo toglie subito dall'indirizzo.
token="$(env_leggi . INSTALLAZIONE__TOKEN)"
dominio="$(dotenv LIMEN_DOMINIO)"
porta="$(dotenv LIMEN_HTTPS_PORT)"
[ "$porta" != 443 ] || porta=""
if [ -n "$dominio" ]; then base="https://$dominio${porta:+:$porta}"; else base="http://localhost:5173"; fi
if [ -n "$token" ]; then
  printf '\nLo stato dei dati, e i download, dal browser:\n  %s/#/installazione?token=%s\n' "$base" "$token"
else
  printf '\nLo stato dei dati, dal browser: %s/#/installazione\n' "$base"
fi

# Su localhost Caddy firma il certificato con una CA sua, che il browser non
# conosce: finché non la si rende attendibile la mappa non arriva alle API e
# dice «Connessione assente». La porta 5173 non è un'alternativa: è il backend
# del proxy, e lì /api non c'è.
if [ "$dominio" = localhost ]; then
  ca="$RADICE/caddy-localhost-ca.crt"
  if docker cp limen-proxy:/data/caddy/pki/authorities/local/root.crt "$ca" >/dev/null 2>&1; then
    case "$(uname -s)" in
      Darwin) fidati="sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain $ca" ;;
      *) fidati="sudo cp $ca /usr/local/share/ca-certificates/ && sudo update-ca-certificates" ;;
    esac
    cat <<FINE

Il certificato di $base è di una CA locale di Caddy. Una volta sola:
  $fidati
poi chiudi e riapri il browser (Firefox ha un archivio suo: Impostazioni,
Certificati, Importa). Usa $base, non la porta 5173.
FINE
  fi
fi
