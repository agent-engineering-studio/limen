#!/usr/bin/env bash
# Il profilo meteo (#862): l'unico modo di scrivere OPENMETEO__PROFILE nel .env.
#
#   ./scripts/weather_profile.sh autonomous   canary, poi il profilo; rifiuta se il canary fallisce
#   ./scripts/weather_profile.sh public       rollback all'API pubblica, senza canary
#
# Rieseguibile: scrivere il profilo che c'è già non cambia il file. Il profilo
# vince sugli OPENMETEO__*_URL singoli, quindi non c'è altro da togliere: i
# vecchi URL restano nel .env, ignorati, e `limen weather-profile status` li
# elenca. Dopo la scrittura ricrea api e worker, che leggono il .env solo
# alla creazione. La procedura completa: docs/runbook.md, «Profilo meteo».
#
# Il canary gira nel container del worker quando c'è (sull'host di un'installa-
# zione nuova c'è solo Docker, e il worker vede l'istanza come la vedranno i
# consumatori: http://openmeteo:8080); senza worker, dall'host con uv sulla
# porta di loopback (OPENMETEO_BASE_URL, default http://127.0.0.1:8085).
#
# Variabili:
#   WEATHER_ENV_FILE         il file da scrivere (.env)
#   WEATHER_RECREATE=0       scrive il profilo senza ricreare api e worker
#   LIMEN_WEATHER_PREFLIGHT=1  canary in un core usa-e-getta, prima dello stack
#   LIMEN_COMPOSE            le opzioni di compose (default: quelle di scripts/stack.sh)
#   LIMEN_WORKER_CONTAINER   il container di limen-core (limen-core)
set -euo pipefail

cd "$(dirname "$0")/.."

PROFILO="${1:-}"
BASE="${OPENMETEO_BASE_URL:-http://127.0.0.1:8085}"
WORKER="${LIMEN_WORKER_CONTAINER:-limen-core}"
ENV_FILE="${WEATHER_ENV_FILE:-.env}"
RICREA="${WEATHER_RECREATE:-1}"
# Le stesse opzioni di `make up`: ricreare il worker con un insieme di file
# diverso perderebbe le sue sovrapposizioni.
if [ -z "${LIMEN_COMPOSE:-}" ]; then
  # shellcheck source=stack.sh
  . scripts/stack.sh
fi
COMPOSE="$LIMEN_COMPOSE"

case "$PROFILO" in
  autonomous | public) ;;
  *) sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
esac
[ -f "$ENV_FILE" ] || { echo "manca $ENV_FILE" >&2; exit 1; }

worker_attivo() {
  docker inspect -f '{{.State.Running}}' "$WORKER" 2>/dev/null | grep -q true
}

# Riscrive il file sul posto (`cat >`, non `mv`): il .env porta dei segreti e
# nasce 0600, un `mv` gli darebbe i permessi dell'umask. Niente `sed -i`, che
# GNU e BSD non accettano uguale. Le righe commentate non si toccano; più
# righe attive diventano una. Esce con 1 se il profilo c'era già.
scrivi_profilo() {
  local valore="$1"
  if [ "$(grep -c "^OPENMETEO__PROFILE=" "$ENV_FILE" || true)" = 1 ] &&
    grep -qx "OPENMETEO__PROFILE=$valore" "$ENV_FILE"; then
    echo "[weather] OPENMETEO__PROFILE=$valore già impostato in $ENV_FILE"
    return 1
  fi
  if grep -q "^OPENMETEO__PROFILE=" "$ENV_FILE"; then
    (
      umask 077
      awk -v v="$valore" '
        index($0, "OPENMETEO__PROFILE=") == 1 { if (!f) print "OPENMETEO__PROFILE=" v; f = 1; next }
        { print }' "$ENV_FILE" >"$ENV_FILE.nuovo"
    ) && cat "$ENV_FILE.nuovo" >"$ENV_FILE"
    rm -f "$ENV_FILE.nuovo"
  else
    printf '\n# Il profilo meteo (#862): scritto da scripts/weather_profile.sh.\nOPENMETEO__PROFILE=%s\n' \
      "$valore" >>"$ENV_FILE"
  fi
  echo "[weather] OPENMETEO__PROFILE=$valore scritto in $ENV_FILE"
}

if [ "$PROFILO" = autonomous ]; then
  if [ "${LIMEN_WEATHER_PREFLIGHT:-0}" = 1 ]; then
    # shellcheck disable=SC2086 # COMPOSE sono opzioni da dividere
    docker compose $COMPOSE run -T --rm --no-deps core limen weather-profile check
  elif worker_attivo; then
    docker exec "$WORKER" limen weather-profile check
  else
    uv run limen weather-profile check --base-url "$BASE"
  fi || {
    echo "[weather] canary non passato: OPENMETEO__PROFILE non è stato scritto." >&2
    echo "          Il meteo resta dov'era. scripts/stack.sh compose logs openmeteo, poi riprova." >&2
    exit 1
  }
fi

scrivi_profilo "$PROFILO" || exit 0

if [ "$RICREA" = 0 ]; then
  echo "[weather] WEATHER_RECREATE=0: api e core prendono il profilo al prossimo make up."
elif worker_attivo; then
  # shellcheck disable=SC2086 # COMPOSE sono opzioni da dividere
  docker compose $COMPOSE up -d --no-deps api core
  echo "[weather] api e core ricreati. mcp e lab, se li usi, lo prendono al prossimo make up."
else
  echo "[weather] stack non avviato: il profilo vale dal prossimo make up."
fi
if [ "$PROFILO" = public ]; then
  echo "[weather] L'API pubblica è solo non commerciale, con un tetto di 10.000 chiamate al giorno:"
  echo "          gli sweep di tutta Italia lo superano (#142). Si torna con scripts/weather_profile.sh autonomous."
fi
