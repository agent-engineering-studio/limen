#!/usr/bin/env bash
# Carica l'export di 01-esporta.sh sulla share `backup` e lo ripristina nel
# PostgreSQL di Azure con `limen restore`, dal job `limen-cli`.
#
#   ./scripts/03-ripristina.sh                 l'ultimo backup dell'export
#   ./scripts/03-ripristina.sh backup/<istante>/
#
# `limen restore` verifica sha256 e righe del manifest e si rifiuta su un
# database con client connessi: per questo le app non devono esistere ancora.
. "$(dirname "$0")/_comune.sh"

carica_config
EXPORT_DIR="${LIMEN_AZ_EXPORT_DIR:-/tmp/limen-azure-export}"

for app in api worker mcp tiles; do
  if az containerapp show --name "${LIMEN_AZ_NOME}-${app}" --resource-group "$AZ_RESOURCE_GROUP" \
       --output none 2>/dev/null; then
    muori "${LIMEN_AZ_NOME}-${app} esiste già: il ripristino sovrascrive il database. Vedi README, «Rifare il ripristino»"
  fi
done

[ -d "$EXPORT_DIR/backup" ] || muori "manca ${EXPORT_DIR}/backup: prima ./scripts/01-esporta.sh (e copia la cartella qui)"
chiave="${1:-$(cd "$EXPORT_DIR" && ls -d backup/*/ | sort | tail -1)}"
[ -f "$EXPORT_DIR/${chiave}manifest.json" ] || muori "${chiave}: manca il manifest"
[ -f "$EXPORT_DIR/${chiave}ruoli.sql.origine" ] \
  || muori "${chiave}: ruoli non adattati ad Azure (ruoli_azure.py non è passato: rilancia 01-esporta.sh)"

st="$(output backupStorageAccount)"
scade="$(date -u -d '+2 hours' +%Y-%m-%dT%H:%MZ 2>/dev/null || date -u -v+2H +%Y-%m-%dT%H:%MZ)"
sas="$(az storage account generate-sas --account-name "$st" --services f --resource-types sco \
  --permissions rwlc --expiry "$scade" --https-only --output tsv)"
msg "carico ${chiave} su ${st}/backup"
# `cartella/*`: il contenuto dentro backup/<istante>/, non una cartella in più.
azcopy copy "${EXPORT_DIR}/${chiave}*" "https://${st}.file.core.windows.net/backup/${chiave}?${sas}" \
  --recursive --overwrite=ifSourceNewer --log-level=WARNING >/dev/null

esegui_job "limen restore --conferma --chiave ${chiave}"
msg "ripristino riuscito: righe del manifest ritrovate tutte"
msg "prossimo passo: ./scripts/04-avvia.sh"
