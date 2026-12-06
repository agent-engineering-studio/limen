#!/usr/bin/env bash
# Cosa risponde davvero: endpoint pubblici, tile, job del worker, layer
# statici. Solo letture.
#
#   ./scripts/06-verifica.sh            controlli HTTP
#   ./scripts/06-verifica.sh --dati     anche `limen data-status` e `limen jobs` nel job
. "$(dirname "$0")/_comune.sh"

carica_config
url="https://${LIMEN_AZ_DOMINIO:-$(output proxyFqdn)}"
esito=0

prova() {
  local nome="$1" percorso="$2" codice
  codice="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "${url}${percorso}")"
  if [ "$codice" = 200 ]; then msg "ok    ${nome} (${percorso})"
  else msg "KO    ${nome} (${percorso}): HTTP ${codice}"; esito=1; fi
}

prova "API viva"          /health
prova "API pronta"        /ready
prova "SPA"               /
prova "job del worker"    /api/status/jobs
prova "tile server"       /tiles/index.json

# Il worker non ha ingresso: si guarda che la sua replica giri.
stato="$(az containerapp replica list --name "${LIMEN_AZ_NOME}-worker" --resource-group "$AZ_RESOURCE_GROUP" \
  --query '[0].properties.runningState' --output tsv 2>/dev/null || true)"
repliche="$(az containerapp replica list --name "${LIMEN_AZ_NOME}-worker" --resource-group "$AZ_RESOURCE_GROUP" \
  --query 'length(@)' --output tsv 2>/dev/null || echo 0)"
if [ "$repliche" = 1 ] && [ "$stato" = Running ]; then msg "ok    worker: una replica, in esecuzione"
else msg "KO    worker: ${repliche} repliche, stato ${stato:-?} (deve essere 1, Running)"; esito=1; fi

if [ "${1:-}" = --dati ]; then
  esegui_job "limen data-status && limen jobs" || esito=1
  msg "il resoconto è nei log del job (comando sopra)"
fi

if [ "$esito" = 0 ]; then msg "tutto risponde: ${url}"
else msg "qualcosa non risponde: vedi README, «Problemi noti»"; fi
exit "$esito"
