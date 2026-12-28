#!/usr/bin/env bash
# Limen su una macchina nuova, con un solo comando (#405, epic #409): dal clone
# al link nel browser. I dati si scaricano dalla pagina che si apre alla fine.
#
#   ./scripts/installa.sh [--dominio limen.example.org] [--regioni puglia,basilicata]
#                         [--meteo autonomous|public] [--disco /Volumes/NOME|interno]
#
# Su Linux serve Docker. Su un Mac basta Homebrew: con --disco, o senza un Docker
# acceso, Limen usa una macchina Colima sua, sul disco esterno o in ~/limen-data.
# Rieseguibile: un .env esistente non si sovrascrive, si completano solo le
# chiavi che mancano. Il ripristino da backup resta `nuovo_host.sh --ripristina`.
set -euo pipefail

cd "$(dirname "$0")/.."

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
ok() { printf '  [ok]    %s\n' "$*"; }
nota() { printf '  [nota]  %s\n' "$*"; }
stop() { printf '  [NO]    %s\n' "$*" >&2; exit 1; }

DOMINIO=""
REGIONI=""
METEO=""
DISCO=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dominio) DOMINIO="${2:?--dominio vuole il nome}"; shift 2 ;;
    --regioni) REGIONI="${2:?--regioni vuole un elenco, o tutte}"; shift 2 ;;
    --meteo) METEO="${2:?--meteo vuole autonomous o public}"; shift 2 ;;
    --disco) DISCO="${2:?--disco vuole /Volumes/NOME, o interno}"; shift 2 ;;
    *) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
  esac
done

# shellcheck source=env.sh
. scripts/env.sh
valore() { env_leggi . "$1"; }

# --- Il Docker di Limen su un Mac (Colima) -----------------------------------
SISTEMA="$(uname -s)"
COLIMA=""  # la cartella di Limen, se usa una macchina Colima sua
conferma() {  # conferma DOMANDA: sì solo da un terminale
  [ -t 0 ] || return 1
  local risposta=""
  printf '  %s [s/N] ' "$1"
  read -r risposta || true
  case "$risposta" in s | S | si | sì | SI | Sì) ;; *) return 1 ;; esac
}
[ -z "$DISCO" ] || [ "$SISTEMA" = Darwin ] || stop "--disco serve solo su macOS: su Linux basta DATA_ROOT nel .env"
if [ "$SISTEMA" = Darwin ]; then
  socket_attuale="$(valore LIMEN_DOCKER_HOST)"
  if [ -z "$DISCO" ] && [ -z "$socket_attuale" ] && ! docker info >/dev/null 2>&1; then
    say "Docker"
    conferma "Nessun Docker acceso. Uso Colima sul disco interno, in ~/limen-data?" ||
      stop "nessun Docker acceso: avvia Docker Desktop, oppure passa --disco /Volumes/NOME (o --disco interno)"
    DISCO=interno
  fi
  case "$DISCO" in
    "") COLIMA="$(printf '%s' "$socket_attuale" | sed -n 's|^unix://\(/.*\)/colima/limen/docker\.sock$|\1|p')" ;;
    interno) COLIMA="$HOME/limen-data" ;;
    /*) DISCO="${DISCO%/}"; scripts/mac.sh verifica "$DISCO" || exit 1; COLIMA="$DISCO/limen" ;;
    *) stop "--disco vuole un percorso assoluto, es. /Volumes/NOME, o interno" ;;
  esac
fi
if [ -n "$COLIMA" ]; then
  say "Colima in $COLIMA"
  socket="unix://$COLIMA/colima/limen/docker.sock"
  # Un'installazione che c'è già non si sposta da sola: i suoi dati resterebbero indietro.
  [ -z "$socket_attuale" ] || [ "$socket_attuale" = "$socket" ] ||
    stop "il .env usa già un altro Docker ($socket_attuale): sposta i dati, poi correggi LIMEN_DOCKER_HOST"
  dati="$(valore DATA_ROOT)"
  case "${dati:-$COLIMA/}" in
    "$COLIMA"/*) ;;
    *) stop "DATA_ROOT nel .env è $dati, che Colima non vede: sposta i dati in $COLIMA/dati, poi correggi DATA_ROOT" ;;
  esac
  mancano=()
  command -v colima >/dev/null || mancano+=(colima)
  command -v docker >/dev/null || mancano+=(docker)
  docker compose version >/dev/null 2>&1 || mancano+=(docker-compose)
  docker buildx version >/dev/null 2>&1 || mancano+=(docker-buildx)
  if [ "${#mancano[@]}" -gt 0 ]; then
    command -v brew >/dev/null || stop "mancano ${mancano[*]} e Homebrew per installarli: https://brew.sh, poi rilancia"
    conferma "Installo con Homebrew: ${mancano[*]}?" || stop "mancano ${mancano[*]}: brew install ${mancano[*]}, poi rilancia"
    brew install "${mancano[@]}"
    # Homebrew non mette i plugin dove docker li cerca.
    for plugin in docker-compose docker-buildx; do
      case " ${mancano[*]} " in *" $plugin "*)
        mkdir -p "$HOME/.docker/cli-plugins"
        ln -sfn "$(brew --prefix)/opt/$plugin/bin/$plugin" "$HOME/.docker/cli-plugins/$plugin" ;;
      esac
    done
  fi
  memoria_mac=$(($(sysctl -n hw.memsize) / 1073741824))
  [ "$memoria_mac" -ge 16 ] || nota "questo Mac ha ${memoria_mac} GB di memoria: scegli una o due regioni, non tutta Italia."
fi

# --- .env --------------------------------------------------------------------
say "configurazione (.env)"
if [ ! -f .env ]; then
  # Conterrà dei segreti: nasce leggibile solo da chi installa.
  (umask 077 && cp .env.example .env)
  ok ".env creato da .env.example"
fi

scrivi() {  # scrivi NOME valore
  local nome="$1" valore="$2"
  if grep -q "^$nome=" .env; then
    # `cat >` e non `mv`, per tenere i permessi del file (come in nuovo_host.sh).
    (umask 077 && awk -v n="$nome" -v v="$valore" \
      'index($0, n "=") == 1 { print n "=" v; next } { print }' .env >.env.nuovo)
    cat .env.nuovo >.env
    rm -f .env.nuovo
  else
    printf '%s=%s\n' "$nome" "$valore" >>.env
  fi
  ok "$nome=$valore"
}
# Una chiave con un valore non si tocca; una vuota o assente prende il default.
imposta() {  # imposta NOME valore
  [ -n "$(valore "$1")" ] || scrivi "$1" "$2"
}

if [ -n "$COLIMA" ]; then
  [ -z "$DISCO" ] || [ "$DISCO" = interno ] || imposta LIMEN_DISCO_DATI "$DISCO"
  imposta LIMEN_DOCKER_HOST "$socket"
  imposta DATA_ROOT "$COLIMA/dati"
  # Rilanciato senza --disco, il disco lo dice il .env: prima di creare cartelle.
  scripts/stack.sh disco || exit 1
  # Prima della macchina, che la monta: fuori dal disco dei dati.
  if [ -z "$(valore BACKUP__BUCKET)" ]; then
    imposta LIMEN_BACKUP_DIR "$HOME/limen-backup"
    mkdir -p "$(valore LIMEN_BACKUP_DIR)"
  fi
  mkdir -p "$(valore DATA_ROOT)"
  scripts/mac.sh macchina
  export DOCKER_HOST="$socket"
elif [ -n "$(valore LIMEN_DOCKER_HOST)" ]; then
  # Lo stesso Docker di stack.sh e nuovo_host.sh.
  DOCKER_HOST="$(valore LIMEN_DOCKER_HOST)"
  export DOCKER_HOST
fi

# --- Prerequisiti ------------------------------------------------------------
say "prerequisiti"
command -v docker >/dev/null || stop "manca Docker: https://docs.docker.com/get-docker/"
docker info >/dev/null 2>&1 || stop "Docker non risponde: avvialo, o aggiungi l'utente al gruppo docker"
docker compose version >/dev/null 2>&1 || stop "manca il plugin compose v2 (docker compose)"
command -v openssl >/dev/null || stop "manca openssl"
ok "Docker e compose"

memoria_gb=$(($(docker info --format '{{.MemTotal}}') / 1024 / 1024 / 1024))
if [ "$memoria_gb" -lt 8 ]; then
  nota "Docker ha ${memoria_gb} GB di memoria: sotto gli 8 il caricamento dei dati può fallire."
fi
if [ "$SISTEMA" = Darwin ]; then
  if [ -z "$COLIMA" ]; then
    nota "macOS: disattiva in Docker Desktop «Automatically check for updates»: un aggiornamento"
    nota "a metà caricamento riavvia tutto, e può azzerare i volumi."
  fi
  if pmset -g 2>/dev/null | grep -Eq '^ *sleep +[1-9]'; then
    nota "macOS: la sospensione è attiva e ferma i container: sudo pmset -a sleep 0"
  fi
fi

# Un .env di prima del 2026-11-25 ha LIMEN_DATA_ROOT: la radice resta quella.
vecchia="$(valore LIMEN_DATA_ROOT)"
imposta DATA_ROOT "${vecchia:-$HOME/limen-data}"

if [ -z "$DOMINIO" ] && [ -z "$(valore LIMEN_DOMINIO)" ] && [ -t 0 ]; then
  printf '  Dominio pubblico del server (Invio per usarlo solo da questa macchina): '
  read -r DOMINIO || DOMINIO=""
fi
# Il dominio chiesto con --dominio vince su quello del .env: è una scelta esplicita.
if [ -n "$DOMINIO" ] && [ "$DOMINIO" != "$(valore LIMEN_DOMINIO)" ]; then
  scrivi LIMEN_DOMINIO "$DOMINIO"
  if [ "$DOMINIO" = localhost ]; then
    scrivi LIMEN_PROXY_BIND 127.0.0.1
  else
    scrivi LIMEN_PROXY_BIND 0.0.0.0
    # Le porte spostate per localhost: i certificati di un dominio vogliono 80 e 443.
    [ -z "$(valore LIMEN_HTTP_PORT)" ] || scrivi LIMEN_HTTP_PORT 80
    [ -z "$(valore LIMEN_HTTPS_PORT)" ] || scrivi LIMEN_HTTPS_PORT 443
  fi
fi
imposta LIMEN_DOMINIO localhost

# Le regioni (#407): una Protezione Civile regionale non ha bisogno delle
# 312.550 celle di tutta Italia, né delle ore per riempirle. Si chiede una
# volta; le altre si aggiungono dopo dalla pagina di installazione.
if [ -z "$REGIONI" ] && [ -z "$(valore INSTALLAZIONE__REGIONI)" ] && [ -t 0 ]; then
  printf '  Regioni da monitorare, separate da virgole (es. puglia,basilicata; Invio per tutta Italia): '
  read -r REGIONI || REGIONI=""
fi
if [ -n "$REGIONI" ]; then
  REGIONI="$(printf '%s' "$REGIONI" | tr '[:upper:] ' '[:lower:],' | tr -s ,)"
  REGIONI="${REGIONI#,}"
  REGIONI="${REGIONI%,}"
  if [ "$REGIONI" != tutte ]; then
    for r in ${REGIONI//,/ }; do
      grep -q "\"id\":\"it-${r#it-}\"" src/limen/data/seed/italy_regions_aoi.geojson ||
        stop "regione sconosciuta: $r (es. puglia, emilia-romagna, trentino-alto-adige)"
    done
  fi
  [ "$REGIONI" = "$(valore INSTALLAZIONE__REGIONI)" ] || scrivi INSTALLAZIONE__REGIONI "$REGIONI"
fi
imposta INSTALLAZIONE__REGIONI tutte
# «Solo da questa macchina» deve esserlo: il default del compose è 0.0.0.0.
if [ "$(valore LIMEN_DOMINIO)" = localhost ]; then
  imposta LIMEN_PROXY_BIND 127.0.0.1
else
  imposta LIMEN_PROXY_BIND 0.0.0.0
fi

# Su un computer dove 443 è già di un altro programma l'indirizzo finale aprirebbe
# quello: Docker in una macchina virtuale non se ne accorge. Con un dominio vero
# la porta non si può spostare (certificati), e lo si dice soltanto.
occupata() {  # occupata PORTA: qualcuno risponde, e non è il proxy di Limen
  local esito=0 ca
  # `localhost` prova IPv4 e IPv6, come il browser; mai dal proxy aziendale.
  curl -q --noproxy '*' -sk -o /dev/null --max-time 2 "https://localhost:$1" 2>/dev/null || esito=$?
  case "$esito" in 7 | 127) return 1 ;; esac
  # Non `| grep -q`: esce alla prima riga e, con pipefail, docker fermato a metà sembra un no.
  grep -q ":$1\$" <<<"$(docker port limen-proxy 2>/dev/null)" || return 0
  # Limen pubblica proprio questa porta: ma risponde lui? Con un dominio, o sulla 80, non si può
  # chiedere; su localhost lo dice il certificato, firmato dalla sua CA.
  if [ "$1" = 80 ] || [ "$(valore LIMEN_DOMINIO)" != localhost ]; then return 1; fi
  ca="$(mktemp)"
  esito=0
  if docker cp limen-proxy:/data/caddy/pki/authorities/local/root.crt "$ca" >/dev/null 2>&1; then
    # Due tentativi: un proxy lento o che riparte non è un altro programma.
    for _ in 1 2; do
      esito=0
      curl -q --noproxy '*' -s --cacert "$ca" -o /dev/null --max-time 10 "https://localhost:$1" 2>/dev/null || esito=$?
      [ "$esito" != 0 ] || break
      sleep 1
    done
  fi
  rm -f "$ca"
  [ "$esito" != 0 ]
}
porta_libera() {  # porta_libera NOME PORTA…: la prima libera, scritta solo se non è quella di sempre
  local nome="$1" solita="$2" porta
  [ -z "$(valore "$nome")" ] || return 0
  shift
  for porta in "$@"; do
    occupata "$porta" && continue
    [ "$porta" = "$solita" ] || { nota "la porta $solita è di un altro programma: uso $porta"; scrivi "$nome" "$porta"; }
    return 0
  done
  stop "le porte $* sono tutte occupate: scegline una libera con $nome nel .env"
}
if [ "$(valore LIMEN_DOMINIO)" = localhost ]; then
  porta_libera LIMEN_HTTP_PORT 80 8088 8888
  porta_libera LIMEN_HTTPS_PORT 443 8443 9443
elif occupata 443; then
  nota "la porta 443 è già usata: finché non si libera, $(valore LIMEN_DOMINIO) non sarà raggiungibile"
fi

# Le credenziali Sentinel-1 (`limen ems-sentinel1`, opzionali) sono un segreto
# del compose: un file che non c'è ferma api e worker all'avvio. /dev/null, come
# la chiave CLMS, finché qualcuno non ne ha bisogno.
if [ ! -f secrets/cdse.json ]; then
  imposta LIMEN_CDSE_SECRET_FILE /dev/null
elif [ -n "$COLIMA" ] && [ -z "$(valore LIMEN_CDSE_SECRET_FILE)" ]; then
  # Colima monta solo la cartella dei dati: da secrets/ il container non partirebbe.
  mkdir -p "$COLIMA/secrets" && chmod 700 "$COLIMA/secrets"
  install -m 600 secrets/cdse.json "$COLIMA/secrets/cdse.json"
  imposta LIMEN_CDSE_SECRET_FILE "$COLIMA/secrets/cdse.json"
fi

# Le immagini seguono il commit di questo clone, anche con un tag già nel .env:
# compose e codice devono essere della stessa versione, e tornare indietro è un
# `git checkout`. CI le pubblica solo da main, per amd64 e arm64 (le più vecchie
# solo per amd64): altrimenti si costruiscono qui, o si resta sul tag che c'è,
# dicendolo.
pubblicata() {  # pubblicata IMMAGINE: c'è per questa architettura?
  local elenco
  elenco="$(docker manifest inspect "$1" 2>/dev/null)" || return 1
  case "$(uname -m)" in
    x86_64) ;;
    arm64 | aarch64) grep -q '"architecture": *"arm64"' <<<"$elenco" ;;
    *) return 1 ;;
  esac
}
prefisso=ghcr.io/agent-engineering-studio/limen-
tag="sha-$(git rev-parse --short=7 HEAD)"
attuale="$(valore LIMEN_IMAGE_TAG)"
if [ "$attuale" = "$tag" ]; then
  ok "immagini $tag"
elif pubblicata "${prefisso}api:$tag"; then
  imposta LIMEN_IMAGE_PREFIX "$prefisso"
  scrivi LIMEN_IMAGE_TAG "$tag"
elif [ -n "$attuale" ]; then
  nota "nessuna immagine pubblicata per $tag: resto su $attuale, più vecchia di questo codice."
else
  nota "nessuna immagine pubblicata per $tag ($(uname -m)): le costruisco qui (qualche minuto)."
fi

# IRENE riserva 7 GB di memoria e scarica pesi di terzi senza che nessuno lo
# chiami: chi installa lo accende se gli serve, con LIMEN_IRENE=1.
imposta LIMEN_IRENE 0

# Il profilo meteo (#862), opt-in. `autonomous`: un'istanza Open-Meteo propria
# (profilo compose `meteo`, ~11 GB di disco) per previsione, archivio, portate
# e onde; nuovo_host.sh la avvia, poi `scripts/weather_profile.sh autonomous` scrive il
# profilo SOLO se il canary passa. `public`: l'API pubblica, solo non
# commerciale e con un tetto di 10.000 chiamate al giorno che gli sweep di
# tutta Italia superano in un tick (#142): incendio e alluvione resterebbero
# «non misurati». Un .env che ha già un profilo, o gli URL singoli di prima
# della #862, non si tocca.
if [ -z "$METEO" ] && [ -z "$(valore OPENMETEO__PROFILE)" ] &&
  [ -z "$(valore OPENMETEO__FORECAST_URL)" ] && [ -t 0 ]; then
  printf "  Meteo da un'istanza Open-Meteo propria (autonomous) o dall'API pubblica (public)? [autonomous/public] "
  read -r METEO || METEO=""
fi
case "$METEO" in
  "") ;;
  autonomous) export LIMEN_WEATHER_PROFILE=autonomous ;;
  public) scrivi OPENMETEO__PROFILE public ;;
  *) stop "--meteo vuole autonomous o public, non $METEO" ;;
esac
if [ -z "$METEO" ] && [ -z "$(valore OPENMETEO__PROFILE)" ] && [ -z "$(valore OPENMETEO__FORECAST_URL)" ]; then
  nota "meteo dall'API pubblica (tetto 10.000 chiamate/giorno). Per l'istanza propria, che parte con lo stack: scripts/weather_profile.sh autonomous"
fi

# Backup notturno: senza un bucket non se ne fa nessuno. Se non ce n'è uno
# esterno, un MinIO locale (il profilo `backup` di infra/docker/docker-compose.backup.yml): protegge da errori e da un
# database rotto, non da un guasto del disco. I segreti non si stampano.
genera() {  # genera NOME
  [ -n "$(valore "$1")" ] || { scrivi "$1" "$(openssl rand -hex 24)" >/dev/null && ok "$1 generata"; }
}
if [ -z "$(valore BACKUP__BUCKET)" ] || [ "$(valore BACKUP__ENDPOINT_URL)" = http://minio:9000 ]; then
  imposta BACKUP__BUCKET limen-backup
  imposta BACKUP__ENDPOINT_URL http://minio:9000
  imposta BACKUP__ACCESS_KEY_ID limen-backup
  genera BACKUP__SECRET_ACCESS_KEY
  imposta LIMEN_MINIO_ROOT_USER limen-admin
  genera LIMEN_MINIO_ROOT_PASSWORD
  imposta LIMEN_BACKUP_DIR "$HOME/limen-backup"
  case "$(valore LIMEN_BACKUP_DIR)" in
    /*) mkdir -p "$(valore LIMEN_BACKUP_DIR)" ;;
    *) stop "LIMEN_BACKUP_DIR nel .env deve essere un percorso assoluto" ;;
  esac
fi

if [ -n "$(valore GEOSERVER_SOURCE__DB_DSN)" ] && [ "$(valore LIMEN_GEOSERVER)" != 1 ]; then
  nota "GEOSERVER_SOURCE__DB_DSN nel .env vale per i comandi dall'host: senza GeoServer, toglila."
fi

# Prima di avviare o scaricare qualsiasi cosa. Una chiave vuota nel .env vince
# sul default del compose e arriva ai container così: meglio dirlo adesso che
# trovarla ore dopo. Solo i nomi: i valori di un .env non si stampano. Le
# chiavi escluse le genera nuovo_host.sh.
say "controllo del .env"
vuote="$(env_files . | while IFS= read -r f; do
  sed -nE 's/^([A-Za-z_][A-Za-z0-9_]*)=.*/\1/p' "$f" | sort -u | while IFS= read -r k; do
    case "$k" in
      (DB__TILES_PASSWORD | DB__LAB_PASSWORD | DB__LAB_AGENTS_PASSWORD | INSTALLAZIONE__TOKEN | LAB__ADMIN_TOKEN) ;;
      # Vuota la scrive nuovo_host.sh: vuol dire «niente sensori».
      (PUBBLICO__URL) ;;
      # (Le parentesi aperte dei casi servono alla bash 3.2 del Mac.) Il valore che conta è quello del file che vince.
      (*) [[ "$(valore "$k")" =~ [^[:space:]] ]] || printf '          %s (%s)\n' "$k" "${f#./}" ;;
    esac
  done
done)"
if [ -n "$vuote" ]; then
  printf '%s\n' "$vuote" >&2
  stop "queste variabili sono vuote: dai loro un valore o togli la riga, poi rilancia"
fi
case "$(valore DATA_ROOT)" in
  /*) ;;
  *) stop "DATA_ROOT nel .env deve essere un percorso assoluto" ;;
esac
ok "tutte le variabili hanno un valore"

# --- Stack -------------------------------------------------------------------
# Segreti, cartelle, permessi, avvio, seed e link: li fa già nuovo_host.sh.
exec ./scripts/nuovo_host.sh --solo-stack
