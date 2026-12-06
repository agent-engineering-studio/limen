#!/usr/bin/env bash
# Cancella TUTTO il gruppo di risorse: database, share (backup compresi), log.
# Irreversibile: i backup automatici del PostgreSQL e la share `backup`
# spariscono con il gruppo. Prima scarica quello che ti serve.
#
#   ./scripts/99-elimina.sh
. "$(dirname "$0")/_comune.sh"

carica_config
az group show --name "$AZ_RESOURCE_GROUP" --output none 2>/dev/null \
  || muori "il gruppo ${AZ_RESOURCE_GROUP} non esiste"

msg "cancello il gruppo ${AZ_RESOURCE_GROUP} e tutto quello che contiene:"
az resource list --resource-group "$AZ_RESOURCE_GROUP" --query '[].[type,name]' --output tsv \
  | sed 's/^/[azure]   /' >&2
printf '[azure] scrivi il nome del gruppo per confermare: ' >&2
read -r risposta
[ "$risposta" = "$AZ_RESOURCE_GROUP" ] || muori "nome diverso: non cancello niente"

az group delete --name "$AZ_RESOURCE_GROUP" --yes --no-wait
msg "cancellazione avviata (qualche minuto): az group show -n ${AZ_RESOURCE_GROUP}"
