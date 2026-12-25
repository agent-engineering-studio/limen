#!/usr/bin/env bash
# I file di configurazione di Limen: `.env` più uno per contesto, `env/*.env`
# (modelli: `.env.example`, `env/*.env.example`). Una chiave in più file prende il
# valore del .env, che gli script riscrivono; fra due contesti vince l'ultimo in
# ordine alfabetico. `limen.config.settings` legge gli stessi file nello stesso ordine.
#
#   scripts/env.sh args     le opzioni --env-file per docker compose
#   scripts/env.sh files    i file letti, dal più debole al più forte
#
# Incluso (`. scripts/env.sh`) definisce solo le funzioni qui sotto.

# env_files RADICE. `env/` sta accanto al .env vero: nel worktree di produzione il
# .env può essere un link a quello di un altro checkout.
env_files() {
  local principale="$1/.env" cartella f
  cartella="$(dirname "$(readlink -f "$principale" 2>/dev/null || printf '%s' "$principale")")/env"
  [ -e "$principale" ] || cartella="$1/env"
  for f in "$cartella"/*.env "$principale"; do
    [ ! -f "$f" ] || printf '%s\n' "$f"
  done
}

# env_leggi RADICE NOME: il valore com'è scritto, vuoto se la chiave non c'è.
env_leggi() {
  # awk e non sed: chiude la riga anche se il file non finisce con un a capo.
  env_files "$1" | while IFS= read -r f; do
    awk -v k="$2=" 'index($0, k) == 1 { v = substr($0, length(k) + 1); c = 1 } END { if (c) print v }' "$f"
  done | tail -n 1
}

# env_ha RADICE NOME: la riga c'è, anche vuota?
env_ha() {
  local f
  while IFS= read -r f; do
    if grep -q "^$2=" "$f"; then return 0; fi
  done < <(env_files "$1")
  return 1
}

# env_args RADICE: riempie ENV_ARGS con le opzioni --env-file.
env_args() {
  local f
  ENV_ARGS=()
  while IFS= read -r f; do ENV_ARGS+=(--env-file "$f"); done < <(env_files "$1")
}

[ "${BASH_SOURCE[0]}" = "$0" ] || return 0
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  args) env_args .; echo ${ENV_ARGS[@]+"${ENV_ARGS[@]}"} ;;
  files) env_files . ;;
  *) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
esac
