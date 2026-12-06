#!/usr/bin/env bash
# Rete, PostgreSQL, Azure Files, log, ambiente Container Apps e il job
# `limen-cli`. Nessuna app: il ripristino vuole API e worker assenti.
# Rieseguibile: il template è dichiarativo.
#
#   ./scripts/02-infrastruttura.sh
. "$(dirname "$0")/_comune.sh"

carica_config
carica_segreti

az group create --name "$AZ_RESOURCE_GROUP" --location "$AZ_LOCATION" \
  --tags applicazione=limen variante=azure-paas --output none
msg "gruppo ${AZ_RESOURCE_GROUP} in ${AZ_LOCATION}"

msg "deploy dell'infrastruttura (10-20 minuti la prima volta: il database è la parte lunga)"
deploy false >/dev/null

pg="$(output pgHost)"
pg_nome="${pg%%.*}"
# shared_preload_libraries vale solo dopo un riavvio, e pg_cron non si crea
# senza. Il riavvio si fa solo se il parametro aspetta davvero.
if [ "$(az postgres flexible-server parameter show --resource-group "$AZ_RESOURCE_GROUP" \
        --server-name "$pg_nome" --name shared_preload_libraries \
        --query isConfigPendingRestart --output tsv)" = true ]; then
  msg "riavvio di ${pg_nome} per shared_preload_libraries (pg_cron)"
  az postgres flexible-server restart --resource-group "$AZ_RESOURCE_GROUP" --name "$pg_nome" --output none
fi

st="$(output storageAccount)"
chiave="$(az storage account keys list --resource-group "$AZ_RESOURCE_GROUP" \
  --account-name "$st" --query '[0].value' --output tsv)"
# Le sottocartelle che le app montano con subPath: devono esistere prima.
for d in datasets reports reports/site egms-client geoserver tiles mlruns .limen-azure; do
  az storage directory create --account-name "$st" --account-key "$chiave" \
    --share-name dati --name "$d" --output none
done
msg "share dati: sottocartelle pronte"

msg "infrastruttura pronta"
msg "  PostgreSQL: ${pg} (solo dalla rete privata)"
msg "  storage:    ${st} (app), $(output backupStorageAccount) (backup, GRS)"
msg "  segreti:    ${SEGRETI} — copiali in un posto sicuro fuori da questa macchina"
msg "prossimo passo: ./scripts/03-copia-dati.sh"
