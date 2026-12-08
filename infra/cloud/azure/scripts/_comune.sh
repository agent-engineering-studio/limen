# Funzioni comuni agli script di infra/cloud/azure. Si include, non si lancia.
# shellcheck shell=bash

set -euo pipefail

AZURE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG="${AZURE_DIR}/config.env"
APP_ENV="${AZURE_DIR}/app.env"
SEGRETI="${AZURE_DIR}/.segreti.env"

msg() { printf '[azure] %s\n' "$*" >&2; }
muori() { printf '[azure] ERRORE: %s\n' "$*" >&2; exit 1; }

# Una variabile d'ambiente del core di origine (vuota se manca).
env_core() {
  docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "${CORE:-limen-core}" 2>/dev/null \
    | sed -n "s/^$1=//p" | tail -1
}

# Un comando con l'ambiente, la rete e i volumi del core di origine:
# `docker exec` se gira, altrimenti un container usa e getta dalla sua stessa
# immagine. Al passaggio il core è fermo, e riavviarlo farebbe ripartire lo
# scheduler. Uso: nel_core [opzioni di docker] -- comando …
nel_core() {
  local opzioni=() env_file rete
  while [ "$1" != -- ]; do opzioni+=("$1"); shift; done
  shift
  if [ "$(docker inspect -f '{{.State.Running}}' "$CORE")" = true ]; then
    docker exec ${opzioni[@]+"${opzioni[@]}"} "$CORE" "$@"
    return
  fi
  env_file="$(mktemp)"
  docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$CORE" > "$env_file"
  rete="$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{println $k}}{{end}}' "$CORE" | head -1)"
  docker run --rm ${opzioni[@]+"${opzioni[@]}"} --env-file "$env_file" --network "$rete" \
    --volumes-from "$CORE" "$(docker inspect -f '{{.Config.Image}}' "$CORE")" "$@" \
    || { rm -f "$env_file"; return 1; }
  rm -f "$env_file"
}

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
  CORE="${LIMEN_AZ_CORE_CONTAINER:-limen-core}"
  # Tag e DATA_ROOT dal core di origine: gli script girano sul suo host.
  # `inspect` legge anche un container fermo, cioè dopo il passaggio.
  if [ -z "${LIMEN_AZ_IMAGE_TAG:-}" ]; then
    LIMEN_AZ_IMAGE_TAG="$(docker inspect -f '{{.Config.Image}}' "$CORE" 2>/dev/null | sed -n 's/.*:\(sha-[0-9a-f]*\)$/\1/p')"
  fi
  if [ -z "${LIMEN_AZ_DATA_ROOT:-}" ]; then
    LIMEN_AZ_DATA_ROOT="$(env_core DATA_ROOT)"
  fi
  : "${LIMEN_AZ_IMAGE_TAG:?vuoto in config.env e non leggibile dal container ${CORE}}"
  : "${LIMEN_AZ_DATA_ROOT:?vuota in config.env e non leggibile dal container ${CORE}}"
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
  if [ -z "${LIMEN_AZ_LAB_AGENTS_PASSWORD:-}" ]; then
    LIMEN_AZ_LAB_AGENTS_PASSWORD="$(openssl rand -base64 36 | tr -dc 'A-Za-z0-9' | head -c 32)"
    printf 'LIMEN_AZ_LAB_AGENTS_PASSWORD=%s\n' "$LIMEN_AZ_LAB_AGENTS_PASSWORD" >> "$SEGRETI"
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
    "DB__CONNECTION_STRING", "DB__TILES_PASSWORD", "DB__LAB_AGENTS_PASSWORD",
    "LLM__PROVIDER", "LAB__PLANNER_ALLOWED", "DB__COMMAND_TIMEOUT_SECONDS",
    "SCORING__MLFLOW_TRACKING_URI", "SCORING__MLFLOW_ARTIFACT_ROOT",
    "INSTALLAZIONE__TOKEN", "OBJECT_STORE__BACKEND", "OBJECT_STORE__ROOT",
    "SCHEDULER__CACHE_CLEANUP", "SCHEDULER__ENABLED", "API__HOST",
    "API__PG_TILESERV_URL", "DATA_ROOT", "GEOSERVER_SHAPEFILE_DIR", "REPORT__HTML_OUTPUT_DIR",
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
      pgStorageGb="${LIMEN_AZ_PG_STORAGE_GB:-256}" \
      pgAdminPassword="$LIMEN_AZ_PG_ADMIN_PASSWORD" \
      tilesPassword="$LIMEN_AZ_TILES_PASSWORD" \
      labAgentsPassword="$LIMEN_AZ_LAB_AGENTS_PASSWORD" \
      installazioneToken="$LIMEN_AZ_INSTALLAZIONE_TOKEN" \
      dataRoot="$LIMEN_AZ_DATA_ROOT" \
      datiQuotaGb="${LIMEN_AZ_DATI_GB:-4096}" \
      deployMcp="${LIMEN_AZ_MCP:-false}" \
      mcpAdminToken="${LIMEN_AZ_MCP_ADMIN_TOKEN:-}" \
      coreCpu="${LIMEN_AZ_CORE_CPU:-4.0}" \
      coreMemory="${LIMEN_AZ_CORE_MEMORY:-8Gi}" \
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
# volumi del core) e aspetta che finisca; ritorna 1 se fallisce.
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

# Una SAS di account sulle share, valida $2 ore.
sas_file() {
  local scade
  scade="$(date -u -d "+$2 hours" +%Y-%m-%dT%H:%MZ 2>/dev/null || date -u -v+"$2"H +%Y-%m-%dT%H:%MZ)"
  az storage account generate-sas --account-name "$1" --services f --resource-types sco \
    --permissions rwdlc --expiry "$scade" --https-only --output tsv
}

# azcopy in un container con i volumi di $1 (stessi percorsi che vede l'app):
# legge volumi Docker con nome e bind mount allo stesso modo, senza root
# sull'host e senza installare azcopy. L'immagine `limen-azcopy` si costruisce
# una volta: il binario ufficiale è collegato alla glibc, da qui gcompat.
# Uso: azcopy_da limen-core sync /var/lib/limen/objects "https://…?sas" …
azcopy_da() {
  local da="$1"
  shift
  docker image inspect limen-azcopy >/dev/null 2>&1 || docker build --quiet --tag limen-azcopy - >/dev/null <<'DOCKERFILE'
FROM alpine:3.20
RUN apk add --no-cache ca-certificates gcompat \
 && case "$(uname -m)" in aarch64) a=-arm64 ;; *) a= ;; esac \
 && wget -qO- "https://aka.ms/downloadazcopy-v10-linux${a}" | tar -xz -C /tmp \
 && mv /tmp/azcopy_linux_*/azcopy /usr/local/bin/ && rm -rf /tmp/azcopy_linux_*
ENV AZCOPY_LOG_LOCATION=/tmp AZCOPY_JOB_PLAN_LOCATION=/tmp
ENTRYPOINT ["azcopy"]
DOCKERFILE
  docker run --rm --volumes-from "${da}:ro" limen-azcopy "$@"
}
