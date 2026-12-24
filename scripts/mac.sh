#!/usr/bin/env bash
# Limen su un Mac con i dati su un disco esterno (#1070): una macchina Colima
# solo sua, sul disco, separata da Docker Desktop. Il contesto Docker attivo e
# ~/.ssh/config non cambiano, e la macchina vede solo la cartella `limen` del
# disco. Lo stack resta quello di scripts/stack.sh.
#
#   scripts/mac.sh macchina   accende la macchina virtuale (la crea la prima volta)
#   scripts/mac.sh avvia      la macchina, poi i servizi che calcolano
#   scripts/mac.sh ferma      servizi e macchina; i dati restano. Prima di espellere il disco
#   scripts/mac.sh stato      macchina, container e spazio; legge soltanto
#   scripts/mac.sh ambiente   le variabili per usare docker e colima a mano
#
# Nel .env: LIMEN_DISCO_DATI (il disco, APFS) e LIMEN_DOCKER_HOST (vedi `ambiente`).
# Alla creazione: LIMEN_MAC_CPU (8), LIMEN_MAC_MEMORIA_GB (20), LIMEN_MAC_DISCO_GB
# (200: si può ingrandire, mai rimpicciolire).
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=stack.sh
. scripts/stack.sh

stop() { echo "[mac] $*" >&2; exit 1; }

disco=$(env_value LIMEN_DISCO_DATI)
[ -n "$disco" ] || stop "manca LIMEN_DISCO_DATI nel .env, es. LIMEN_DISCO_DATI=/Volumes/NOME"
radice="${disco%/}/limen"
export COLIMA_HOME="$radice/colima"
socket="unix://$COLIMA_HOME/limen/docker.sock"
# Senza laboratorio, agenti e MCP: qui si calcola e si esporta soltanto.
servizi=(postgres openmeteo openmeteo-sync-ifs openmeteo-sync-icon core api pg_tileserv)

controlla() {
  controlla_disco || exit 1
  command -v colima >/dev/null || stop "manca Colima: brew install colima"
  [ -z "${LIMEN_MAC_PROVA:-}" ] || return 0
  [ "$(uname -s)" = Darwin ] || stop "serve macOS: su Linux basta scripts/stack.sh"
  diskutil info "$disco" | grep -q 'File System Personality: *.*APFS' ||
    stop "$disco non è APFS. Non lo formatto: decidi tu."
}

macchina() {
  controlla
  [ -n "${LIMEN_MAC_PROVA:-}" ] || mkdir -p "$COLIMA_HOME"
  colima start limen --activate=false --ssh-config=false \
    --vm-type vz --mount-type virtiofs --mount "$radice:w" \
    --cpus "${LIMEN_MAC_CPU:-8}" --memory "${LIMEN_MAC_MEMORIA_GB:-20}" \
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
    ;;
  ferma)
    controlla
    richiedi_socket
    if colima status limen >/dev/null 2>&1; then
      scripts/stack.sh down
      colima stop limen
    fi
    echo "[mac] fermo: il disco si può espellere"
    ;;
  stato)
    controlla
    colima list
    DOCKER_HOST="$socket" docker ps -a --format 'table {{.Names}}\t{{.Status}}' || true
    df -h "$disco"
    ;;
  ambiente)
    echo "export COLIMA_HOME=$COLIMA_HOME"
    echo "export DOCKER_HOST=$socket"
    ;;
  *) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
