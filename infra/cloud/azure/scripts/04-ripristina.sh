#!/usr/bin/env bash
# Ripristina il dump completo nel PostgreSQL di Azure con `limen restore`,
# dal job `limen-cli`, leggendolo dalla share `backup` (migrazione/).
#
#   ./scripts/04-ripristina.sh                 il dump dell'ultimo 01-esporta.sh
#   ./scripts/04-ripristina.sh backup/<istante>/
#
# `limen restore` verifica sha256 e righe del manifest (di tutte le tabelle,
# qui) e si rifiuta su un database con client connessi: per questo le app non
# devono esistere ancora.
. "$(dirname "$0")/_comune.sh"

carica_config

for app in api core lab-agents mcp tiles; do
  if az containerapp show --name "${LIMEN_AZ_NOME}-${app}" --resource-group "$AZ_RESOURCE_GROUP" \
       --output none 2>/dev/null; then
    muori "${LIMEN_AZ_NOME}-${app} esiste già: il ripristino sovrascrive il database. Vedi README, «Rifare il ripristino»"
  fi
done

chiave="${1:-$(docker run --rm --volumes-from "${CORE}:ro" alpine:3.20 \
  cat "${LIMEN_AZ_DATA_ROOT}/.limen-azure/ULTIMO" 2>/dev/null || true)}"
[ -n "$chiave" ] || muori "quale dump? Passa backup/<istante>/ (lo stampa 01-esporta.sh)"

# - TMPDIR sulla share `dati`: il ripristino scarica il dump nella cartella
#   di lavoro, e decine di GB non stanno nel disco effimero del job.
# - VERSIONI_DA_DIMENTICARE vuota: il dump porta anche le tabelle che il
#   backup notturno salva solo come schema, quindi le loro versioni in
#   `dataset_versions` sono vere e non vanno tolte.
esegui_job "mkdir -p \"\$DATA_ROOT/.limen-azure/tmp\" && TMPDIR=\"\$DATA_ROOT/.limen-azure/tmp\" BACKUP__ROOT=/mnt/backup/migrazione BACKUP__VERSIONI_DA_DIMENTICARE='[]' limen restore --conferma --chiave ${chiave}; e=\$?; rm -rf \"\$DATA_ROOT/.limen-azure/tmp\"; exit \$e"
msg "ripristino riuscito: righe del manifest ritrovate tutte"
msg "prossimo passo: ./scripts/05-avvia.sh"
