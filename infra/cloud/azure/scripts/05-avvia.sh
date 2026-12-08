#!/usr/bin/env bash
# Le app: proxy, web, api, tile, core, lab-agents (e MCP). limen-core applica
# le migrazioni al boot (e la password dei ruoli ristretti); API e lab-agents
# aspettano lo schema. Con LIMEN_AZ_DOMINIO lega il dominio con un
# certificato gestito.
#
#   ./scripts/05-avvia.sh
. "$(dirname "$0")/_comune.sh"

carica_config
carica_segreti

msg "deploy delle app (${LIMEN_AZ_IMAGE_TAG})"
deploy true >/dev/null
fqdn="$(output proxyFqdn)"
url="https://${fqdn}"

msg "attendo /ready (le migrazioni nuove rispetto al backup girano adesso)"
for _ in $(seq 1 60); do
  if curl -fsS --max-time 10 "${url}/ready" >/dev/null 2>&1; then
    pronta=1; break
  fi
  sleep 10
done
[ "${pronta:-0}" = 1 ] || muori "l'API non risponde dopo 10 minuti: az containerapp logs show -n ${LIMEN_AZ_NOME}-api -g ${AZ_RESOURCE_GROUP} --tail 100"
msg "Limen risponde su ${url}"

if [ -n "${LIMEN_AZ_DOMINIO:-}" ]; then
  app="${LIMEN_AZ_NOME}-proxy"
  verifica="$(az containerapp show --name "$app" --resource-group "$AZ_RESOURCE_GROUP" \
    --query properties.customDomainVerificationId --output tsv)"
  msg "dominio ${LIMEN_AZ_DOMINIO}: servono questi record DNS, poi rilancia"
  msg "  CNAME ${LIMEN_AZ_DOMINIO}        → ${fqdn}"
  msg "  TXT   asuid.${LIMEN_AZ_DOMINIO}  → ${verifica}"
  if az containerapp hostname add --name "$app" --resource-group "$AZ_RESOURCE_GROUP" \
       --hostname "$LIMEN_AZ_DOMINIO" --output none 2>/dev/null \
     && az containerapp hostname bind --name "$app" --resource-group "$AZ_RESOURCE_GROUP" \
       --hostname "$LIMEN_AZ_DOMINIO" --environment "${LIMEN_AZ_NOME}-env" \
       --validation-method CNAME --output none; then
    msg "dominio legato: https://${LIMEN_AZ_DOMINIO} (certificato gestito, rinnovo automatico)"
  else
    msg "dominio non ancora legato: controlla i record DNS e rilancia questo script"
  fi
fi
msg "prossimo passo: ./scripts/06-verifica.sh"
