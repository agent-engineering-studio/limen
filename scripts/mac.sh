#!/usr/bin/env bash
# Limen su un Mac (#1070): una macchina Colima solo sua, su un disco esterno o
# su quello interno, separata da Docker Desktop. Il contesto Docker attivo e
# ~/.ssh/config non cambiano, e la macchina vede solo la cartella di Limen (più
# LIMEN_BACKUP_DIR, se c'è). Lo stack resta quello di scripts/stack.sh.
#
#   scripts/mac.sh macchina   accende la macchina virtuale (la crea la prima volta)
#   scripts/mac.sh avvia      la macchina, i servizi che calcolano, la mappa e il server per Claude
#   scripts/mac.sh ferma      servizi e macchina; i dati restano. Prima di espellere il disco
#   scripts/mac.sh stato      macchina, container e spazio; legge soltanto
#   scripts/mac.sh ambiente   le variabili per usare docker e colima a mano
#   scripts/mac.sh verifica DISCO   il disco è montato e APFS? legge soltanto
#
# Nel .env, li scrive installa.sh: LIMEN_DOCKER_HOST (vedi `ambiente`) e, con i
# dati su un disco esterno APFS, LIMEN_DISCO_DATI.
# LIMEN_MAC_CPU (tutte meno due, al più 8), LIMEN_MAC_MEMORIA_GB (metà di quella
# del Mac, fra 8 e 20), LIMEN_MAC_DISCO_GB (200: si ingrandisce, mai il contrario).
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=stack.sh
. scripts/stack.sh
# shellcheck source=entro.sh
. scripts/entro.sh

stop() { echo "[mac] $*" >&2; exit 1; }

apfs() {
  [ -z "${LIMEN_MAC_PROVA:-}" ] || return 0
  grep -q 'File System Personality: *.*APFS' <<<"$(diskutil info "$1")" ||
    stop "$1 non è APFS. Non lo formatto: decidi tu."
}

if [ "${1:-}" = verifica ]; then
  disco="${2:?verifica vuole il disco, es. /Volumes/NOME}"
  [ "$(df -P "$disco" 2>/dev/null | sed -n '2s/.*%  *//p')" = "$disco" ] ||
    stop "$disco non è un disco montato: collegalo, e scrivi il percorso come /Volumes/NOME"
  apfs "$disco"
  exit 0
fi

disco=$(env_value LIMEN_DISCO_DATI)
if [ -n "$disco" ]; then
  radice="${disco%/}/limen"
else
  # Sul disco interno la cartella la dice il socket: unix://RADICE/colima/limen/docker.sock
  radice=$(env_value LIMEN_DOCKER_HOST | sed -n 's|^unix://\(/.*\)/colima/limen/docker\.sock$|\1|p')
  [ -n "$radice" ] || stop "nel .env mancano LIMEN_DISCO_DATI e LIMEN_DOCKER_HOST: scripts/installa.sh --disco /Volumes/NOME"
fi
export COLIMA_HOME="$radice/colima"
socket="unix://$COLIMA_HOME/limen/docker.sock"
# Gli agenti mai; il laboratorio solo se chiesto, perché pesa su memoria e disco.
servizi=(postgres openmeteo openmeteo-sync-ifs openmeteo-sync-icon core api pg_tileserv)
[ "$(env_value LIMEN_LAB)" != 1 ] || servizi+=(lab)
vista=(frontend-static mcp)
# Fra le viste: se non parte, i calcoli e la mappa non lo aspettano.
[ "$(env_value LIMEN_SATELLITE)" != 1 ] || vista+=(satellite)
indirizzo=http://localhost:5173
if [ -n "$(env_value LIMEN_DOMINIO)" ]; then
  vista+=(proxy)
  porta=$(env_value LIMEN_HTTPS_PORT)
  [ "$porta" != 443 ] || porta=""
  indirizzo="https://$(env_value LIMEN_DOMINIO)${porta:+:$porta}"
fi

controlla() {
  controlla_disco || exit 1
  command -v colima >/dev/null || stop "manca Colima: brew install colima"
  [ -z "${LIMEN_MAC_PROVA:-}" ] || return 0
  [ "$(uname -s)" = Darwin ] || stop "serve macOS: su Linux basta scripts/stack.sh"
  [ -z "$disco" ] || apfs "$disco"
}

fra() { echo $(($1 < $2 ? $2 : $1 > $3 ? $3 : $1)); }  # fra VALORE MINIMO MASSIMO

macchina() {
  controlla
  [ -n "${LIMEN_MAC_PROVA:-}" ] || mkdir -p "$COLIMA_HOME"
  local cpu memoria copie montaggi
  cpu=$(fra $(($(sysctl -n hw.ncpu) - 2)) 2 8)
  memoria=$(fra $(($(sysctl -n hw.memsize) / 1073741824 / 2)) 8 20)
  montaggi=(--mount "$radice:w")
  copie=$(env_value LIMEN_BACKUP_DIR)
  # Dentro la cartella di Limen è già visibile, e Colima rifiuta due montaggi sovrapposti.
  case "$copie/" in
    / | "$radice"/*) ;;
    *) montaggi+=(--mount "$copie:w") ;;
  esac
  colima start limen --activate=false --ssh-config=false \
    --vm-type vz --mount-type virtiofs "${montaggi[@]}" \
    --cpus "${LIMEN_MAC_CPU:-$cpu}" --memory "${LIMEN_MAC_MEMORIA_GB:-$memoria}" \
    --disk "${LIMEN_MAC_DISCO_GB:-200}"
}

richiedi_socket() {
  [ "$(env_value LIMEN_DOCKER_HOST)" = "$socket" ] ||
    stop "nel .env serve LIMEN_DOCKER_HOST=$socket, o i container finirebbero in un altro Docker"
}

case "${1:-}" in
  macchina) macchina ;;
  avvia)
    controlla
    richiedi_socket
    macchina
    scripts/stack.sh compose up -d --no-build "${servizi[@]}"
    # A parte e con un tetto suo: se la mappa non parte o si blocca, i calcoli e
    # l'aggiornamento del sito (refresh.sh dà 20 minuti a tutto) vanno avanti.
    if entro 600 scripts/stack.sh compose up -d --wait --wait-timeout 120 "${vista[@]}"; then
      # Qui le migrazioni sono applicate, e il catalogo delle tile si legge all'avvio.
      scripts/stack.sh compose restart pg_tileserv || echo "[mac] riavvia pg_tileserv: le tile hanno il catalogo di prima" >&2
      echo "[mac] mappa: $indirizzo  Claude: http://127.0.0.1:8766/mcp"
    else
      echo "[mac] i calcoli girano, ma la mappa o il server per Claude non sono partiti: guarda sopra" >&2
    fi
    ;;
  ferma)
    controlla
    richiedi_socket
    if colima status limen >/dev/null 2>&1; then
      scripts/stack.sh down
      colima stop limen
    fi
    # `status` esce con errore anche se non è riuscito a chiedere.
    ! colima list | grep -Eq '^limen +Running' ||
      stop "la macchina è ancora accesa: non espellere il disco, guarda scripts/mac.sh stato"
    echo "[mac] fermo: il disco si può espellere"
    ;;
  stato)
    controlla
    colima list
    DOCKER_HOST="$socket" docker ps -a --format 'table {{.Names}}\t{{.Status}}' || true
    df -h "$radice"
    ;;
  ambiente)
    echo "export COLIMA_HOME=$COLIMA_HOME"
    echo "export DOCKER_HOST=$socket"
    ;;
  *) sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
