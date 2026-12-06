#!/usr/bin/env bash
# Controlla gli strumenti, il login e i provider di risorse. Non crea niente.
# Tutti gli script girano sul server di ORIGINE: leggono dati e container
# di lì (azcopy gira in un container, non serve installarlo).
#   ./scripts/00-prerequisiti.sh
. "$(dirname "$0")/_comune.sh"

manca=0
for c in az python3 openssl curl docker; do
  if command -v "$c" >/dev/null; then msg "ok  $c"; else msg "MANCA $c"; manca=1; fi
done
[ "$manca" -eq 0 ] || muori "installa gli strumenti mancanti (README, «Prerequisiti»)"

az bicep version >/dev/null 2>&1 || az bicep install
az extension add --name containerapp --upgrade --only-show-errors

az account show --output none 2>/dev/null || muori "non sei autenticato: az login"
carica_config
msg "sottoscrizione: $(az account show --query name --output tsv)"

for p in Microsoft.App Microsoft.OperationalInsights Microsoft.DBforPostgreSQL \
         Microsoft.Storage Microsoft.Network; do
  stato="$(az provider show --namespace "$p" --query registrationState --output tsv)"
  if [ "$stato" != Registered ]; then
    msg "registro il provider $p ($stato)"
    az provider register --namespace "$p" --wait
  else
    msg "ok  provider $p"
  fi
done

# Lo SKU del database deve esistere nella regione scelta.
if ! az postgres flexible-server list-skus --location "$AZ_LOCATION" \
     --query "[].supportedServerEditions[].supportedServerSkus[].name" --output tsv \
     | grep -x "${LIMEN_AZ_PG_SKU:-Standard_D4ds_v5}" >/dev/null; then
  muori "${LIMEN_AZ_PG_SKU:-Standard_D4ds_v5} non è disponibile in ${AZ_LOCATION}"
fi
msg "ok  ${LIMEN_AZ_PG_SKU:-Standard_D4ds_v5} in ${AZ_LOCATION}"
docker inspect "$WORKER" >/dev/null 2>&1 \
  || muori "manca il container ${WORKER}: questi script vanno lanciati sul server di origine"
msg "ok  ${WORKER}, DATA_ROOT ${LIMEN_AZ_DATA_ROOT}"
msg "immagini: ${LIMEN_AZ_IMAGE_PREFIX:-ghcr.io/agent-engineering-studio/limen-}{api,web}:${LIMEN_AZ_IMAGE_TAG}"
msg "prerequisiti a posto"
