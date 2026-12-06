# Funzioni comuni agli script di infra/cloud/azure. Si include, non si lancia.
# shellcheck shell=bash

set -euo pipefail

AZURE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_DIR="$(cd "${AZURE_DIR}/../../.." && pwd)"
CONFIG="${AZURE_DIR}/config.env"
APP_ENV="${AZURE_DIR}/app.env"
SEGRETI="${AZURE_DIR}/.segreti.env"

msg() { printf '[azure] %s\n' "$*" >&2; }
muori() { printf '[azure] ERRORE: %s\n' "$*" >&2; exit 1; }

carica_config() {
  [ -f "$CONFIG" ] || muori "manca ${CONFIG}: cp config.env.example config.env e compilalo"
  set -a
  # shellcheck disable=SC1090
  . "$CONFIG"
  set +a
  : "${AZ_SUBSCRIPTION:?manca in config.env}"
  : "${AZ_LOCATION:?manca in config.env}"
  : "${AZ_RESOURCE_GROUP:?manca in config.env}"
  LIMEN_AZ_NOME="${LIMEN_AZ_NOME:-limen}"
  LIMEN_AZ_EXPORT_DIR="${LIMEN_AZ_EXPORT_DIR:-/tmp/limen-azure-export}"
  LIMEN_AZ_SORGENTE_DIR="${LIMEN_AZ_SORGENTE_DIR:-${REPO_DIR}/../limen-deploy}"
  if [ -z "${LIMEN_AZ_IMAGE_TAG:-}" ] && [ -f "${LIMEN_AZ_SORGENTE_DIR}/.env" ]; then
    LIMEN_AZ_IMAGE_TAG="$(sed -n 's/^LIMEN_IMAGE_TAG=//p' "${LIMEN_AZ_SORGENTE_DIR}/.env" | tail -1)"
  fi
  : "${LIMEN_AZ_IMAGE_TAG:?vuoto in config.env e non trovato nel .env di origine}"
  [ "$LIMEN_AZ_IMAGE_TAG" != latest ] || muori "LIMEN_AZ_IMAGE_TAG=latest: serve il tag del commit (sha-…)"
  az account set --subscription "$AZ_SUBSCRIPTION"
}

# Le password che config.env lascia vuote si generano una volta e restano in
# .segreti.env (permessi 600, ignorato da git): rilanciare non le cambia.
carica_segreti() {
  [ -f "$SEGRETI" ] || { umask 077; : > "$SEGRETI"; }
  # shellcheck disable=SC1090
  . "$SEGRETI"
  if [ -z "${LIMEN_AZ_PG_ADMIN_PASSWORD:-}" ]; then
    LIMEN_AZ_PG_ADMIN_PASSWORD="$(openssl rand -base64 36 | tr -dc 'A-Za-z0-9' | head -c 32)Aa1"
    printf 'LIMEN_AZ_PG_ADMIN_PASSWORD=%s\n' "$LIMEN_AZ_PG_ADMIN_PASSWORD" >> "$SEGRETI"
  fi
  if [ -z "${LIMEN_AZ_TILES_PASSWORD:-}" ]; then
    LIMEN_AZ_TILES_PASSWORD="$(openssl rand -base64 36 | tr -dc 'A-Za-z0-9' | head -c 32)"
    printf 'LIMEN_AZ_TILES_PASSWORD=%s\n' "$LIMEN_AZ_TILES_PASSWORD" >> "$SEGRETI"
  fi
  if [ "${LIMEN_AZ_MCP:-false}" = true ] && [ -z "${LIMEN_AZ_MCP_ADMIN_TOKEN:-}" ]; then
    LIMEN_AZ_MCP_ADMIN_TOKEN="$(openssl rand -hex 32)"
    printf 'LIMEN_AZ_MCP_ADMIN_TOKEN=%s\n' "$LIMEN_AZ_MCP_ADMIN_TOKEN" >> "$SEGRETI"
  fi
  if [ -z "${LIMEN_AZ_INSTALLAZIONE_TOKEN:-}" ]; then
    LIMEN_AZ_INSTALLAZIONE_TOKEN="$(openssl rand -hex 32)"
    printf 'LIMEN_AZ_INSTALLAZIONE_TOKEN=%s\n' "$LIMEN_AZ_INSTALLAZIONE_TOKEN" >> "$SEGRETI"
  fi
}

# app.env → JSON [{"name","value"}]; si ferma su un nome che il template
# imposta già (Container Apps rifiuterebbe il doppione).
extra_env_json() {
  if [ ! -f "$APP_ENV" ]; then
    echo '[]'
    return
  fi
  python3 -I - "$APP_ENV" <<'PY'
import json, re, sys

RISERVATE = {
    "DB__CONNECTION_STRING", "DB__TILES_PASSWORD", "DB__COMMAND_TIMEOUT_SECONDS",
    "SCORING__MLFLOW_TRACKING_URI", "SCORING__MLFLOW_ARTIFACT_ROOT",
    "INSTALLAZIONE__TOKEN", "OBJECT_STORE__BACKEND", "OBJECT_STORE__ROOT",
    "SCHEDULER__CACHE_CLEANUP", "SCHEDULER__ENABLED", "API__HOST",
    "API__PG_TILESERV_URL", "OPENMETEO__FORECAST_URL", "OPENMETEO__ARCHIVE_URL",
    "DATA_ROOT", "GEOSERVER_SHAPEFILE_DIR", "REPORT__HTML_OUTPUT_DIR",
    "BACKUP__BACKEND", "BACKUP__ROOT", "BACKUP__CARTELLE", "LOG_JSON",
    "LIMEN_MCP_TRANSPORT", "MCP_ADMIN_TOKEN", "MCP__DATI_APERTI",
}
voci, visti = [], set()
for n, riga in enumerate(open(sys.argv[1], encoding="utf-8"), 1):
    riga = riga.strip()
    if not riga or riga.startswith("#"):
        continue
    m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", riga)
    if not m:
        sys.exit(f"app.env:{n}: non è NOME=valore")
    nome, valore = m.group(1), m.group(2)
    if len(valore) >= 2 and valore[0] == valore[-1] and valore[0] in "'\"":
        valore = valore[1:-1]
    if nome in RISERVATE:
        sys.exit(f"app.env:{n}: {nome} la imposta main.bicep, toglila da app.env")
    if nome in visti:
        sys.exit(f"app.env:{n}: {nome} compare due volte")
    if valore == "":
        continue
    visti.add(nome)
    voci.append({"name": nome, "value": valore})
print(json.dumps(voci))
PY
}

# Il template, in una delle due fasi. Idempotente: rilanciarlo riallinea.
deploy() {
  local apps="$1" extra
  extra="$(extra_env_json)"
  az deployment group create \
    --resource-group "$AZ_RESOURCE_GROUP" \
    --name "limen-$(date -u +%Y%m%dT%H%M%SZ)" \
    --template-file "${AZURE_DIR}/main.bicep" \
    --parameters \
      nome="$LIMEN_AZ_NOME" \
      location="$AZ_LOCATION" \
      deployApps="$apps" \
      imagePrefix="${LIMEN_AZ_IMAGE_PREFIX:-ghcr.io/agent-engineering-studio/limen-}" \
      imageTag="$LIMEN_AZ_IMAGE_TAG" \
      pgSku="${LIMEN_AZ_PG_SKU:-Standard_D4ds_v5}" \
      pgTier="${LIMEN_AZ_PG_TIER:-GeneralPurpose}" \
      pgStorageGb="${LIMEN_AZ_PG_STORAGE_GB:-128}" \
      pgAdminPassword="$LIMEN_AZ_PG_ADMIN_PASSWORD" \
      tilesPassword="$LIMEN_AZ_TILES_PASSWORD" \
      installazioneToken="$LIMEN_AZ_INSTALLAZIONE_TOKEN" \
      deployOpenMeteo="${LIMEN_AZ_OPENMETEO:-true}" \
      deployMcp="${LIMEN_AZ_MCP:-false}" \
      mcpAdminToken="${LIMEN_AZ_MCP_ADMIN_TOKEN:-}" \
      workerCpu="${LIMEN_AZ_WORKER_CPU:-4.0}" \
      workerMemory="${LIMEN_AZ_WORKER_MEMORY:-8Gi}" \
      logDailyCapGb="${LIMEN_AZ_LOG_GB_GIORNO:-1}" \
      extraEnvJson="$extra" \
    --query properties.outputs --output json
}

output() {
  az deployment group list --resource-group "$AZ_RESOURCE_GROUP" \
    --query "[?properties.provisioningState=='Succeeded'] | sort_by(@, &properties.timestamp) | [-1].properties.outputs.$1.value" \
    --output tsv
}

# Esegue una riga di shell nel job `limen-cli` (immagine dell'API, stessi env e
# volumi del worker) e aspetta che finisca; ritorna 1 se fallisce.
# Uso: esegui_job "limen restore --conferma"
# La riga passa come unico argomento di `sh -c`: un argomento che comincia con
# `-` l'az CLI lo leggerebbe come una sua opzione.
esegui_job() {
  local job="${LIMEN_AZ_NOME}-cli" esecuzione stato
  az containerapp job update --name "$job" --resource-group "$AZ_RESOURCE_GROUP" \
    --args "$1" --output none
  esecuzione="$(az containerapp job start --name "$job" --resource-group "$AZ_RESOURCE_GROUP" \
    --query name --output tsv)"
  msg "job ${job}: esecuzione ${esecuzione} (${1})"
  while :; do
    stato="$(az containerapp job execution show --name "$job" --resource-group "$AZ_RESOURCE_GROUP" \
      --job-execution-name "$esecuzione" --query properties.status --output tsv)"
    case "$stato" in
      Succeeded) msg "job ${esecuzione}: riuscito"; return 0 ;;
      Failed|Stopped|Degraded)
        msg "job ${esecuzione}: ${stato}. Log:"
        msg "  az containerapp job logs show -n ${job} -g ${AZ_RESOURCE_GROUP} --execution ${esecuzione} --container limen"
        return 1 ;;
      *) sleep 20 ;;
    esac
  done
}
