#!/usr/bin/env bash
# Sincronizza i modelli meteo nell'istanza Open-Meteo propria (#142).
#
#   ./scripts/openmeteo_sync.sh --check      # non scarica: il canary `limen weather-check`
#   ./scripts/openmeteo_sync.sh              # scarica in anticipo la previsione
#   ./scripts/openmeteo_sync.sh --archive    # anche ERA5, per fwi-backfill, backtest e climatologie
#
# Il sync NON serve ad accendere il servizio: con REMOTE_DATA_DIRECTORY
# l'istanza legge dal bucket alla richiesta e tiene una cache locale, e a
# volume appena creato risponde gia' su tutte le variabili. Serve a togliere
# la latenza della prima lettura e a funzionare senza rete.
#
# Rieseguibile: `sync` scarica solo cio' che manca o e' piu' recente, quindi
# e' anche il cron giornaliero.
set -euo pipefail

VOLUME="${OPENMETEO_VOLUME:-limen-openmeteo-data}"
# Il Docker di Limen, se ne ha uno suo: lo stesso di stack.sh.
# shellcheck source=env.sh
. "$(dirname "$0")/env.sh"
docker_limen="$(env_leggi "$(dirname "$0")/.." LIMEN_DOCKER_HOST)"
[ -z "$docker_limen" ] || export DOCKER_HOST="$docker_limen"
COMPOSE_METEO="$(dirname "$0")/../infra/docker/docker-compose.meteo.yml"
# La stessa immagine dell'istanza e dei sincronizzatori del compose (#862):
# la versione è scritta lì una volta sola, e qui si legge, non si ripete.
# Prima qui c'era `:latest` e là la 1.6.0: due formati diversi sullo stesso volume.
IMAGE="${OPENMETEO_IMAGE:-$(grep -m1 -oE 'ghcr\.io/open-meteo/open-meteo:[0-9A-Za-z._-]+' "${COMPOSE_METEO}")}"
BASE="${OPENMETEO_BASE_URL:-http://127.0.0.1:8085}"
PAST_DAYS="${OPENMETEO_PAST_DAYS:-7}"
ARCHIVE_PAST_DAYS="${OPENMETEO_ARCHIVE_PAST_DAYS:-1825}"

# ECMWF IFS 0.25°: l'unico modello di previsione sul bucket che porta *tutte*
# le variabili che il codice chiede, comprese le due bande di umidità del
# suolo in stile ERA5 (`soil_moisture_0_to_7cm`, `_7_to_28cm`) che ICON non
# ha — ICON usa 0-1/1-3/3-9/9-27/27-81 cm, nomi diversi e strati diversi.
FORECAST_MODEL="${OPENMETEO_FORECAST_MODEL:-ecmwf_ifs025}"
FORECAST_VARS="${OPENMETEO_FORECAST_VARS:-precipitation,temperature_2m,relative_humidity_2m,wind_u_component_10m,wind_v_component_10m,snow_depth,snowfall_water_equivalent,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm}"

# ICON-EU a 7 km: più fine di IFS 0.25° sulla pioggia, che è il segnale su cui
# girano le due griglie grosse. Facoltativo e additivo — sincronizzarlo non
# toglie niente a IFS, e `best_match` sceglie il migliore per variabile.
ICON_MODEL="${OPENMETEO_ICON_MODEL:-dwd_icon_eu}"
ICON_VARS="${OPENMETEO_ICON_VARS:-precipitation,temperature_2m,relative_humidity_2m,wind_u_component_10m,wind_v_component_10m,snow_depth}"

# ERA5 a 0.25°: l'archivio. Non serve allo sweep orario — serve a
# `limen fwi-backfill`, ai backtest e alle climatologie, che chiedono
# `models=era5` (cioè `copernicus_era5`). È il pezzo grosso su disco.
# Prima era `copernicus_era5_land`, che sul bucket non ha pioggia né vento:
# l'archivio sincronizzato rispondeva a vuoto proprio sulle variabili che i
# consumatori chiedono (audit #852). Umidità relativa e velocità del vento
# non si sincronizzano: l'istanza le ricava da temperatura, punto di rugiada
# e componenti u/v.
ARCHIVE_MODEL="${OPENMETEO_ARCHIVE_MODEL:-copernicus_era5}"
ARCHIVE_VARS="${OPENMETEO_ARCHIVE_VARS:-precipitation,temperature_2m,dew_point_2m,wind_u_component_10m,wind_v_component_10m,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm,snowfall_water_equivalent}"

sync() {
  local model="$1" vars="$2" days="$3"
  echo "==> sync ${model} (${days} giorni indietro)"
  docker run --rm -v "${VOLUME}:/app/data" "${IMAGE}" \
    sync "${model}" "${vars}" --past-days "${days}"
}

check() {
  # Il canary (#862): per ogni consumatore — sweep, scheda «Come nasce»,
  # API_30, backtest su era5, train su cerra, GloFAS, onde — le sue variabili
  # con i suoi modelli, contando i valori non nulli. Esce con 1 se una serie
  # è vuota: un 200 con la serie tutta `null` è il guasto tipico, e il
  # healthcheck del container non lo vede (risponde anche a volume vuoto).
  uv run limen weather-check --base-url "${BASE}"
}

case "${1:-}" in
  --check)
    check
    ;;
  --archive)
    sync "${FORECAST_MODEL}" "${FORECAST_VARS}" "${PAST_DAYS}"
    sync "${ICON_MODEL}" "${ICON_VARS}" "${PAST_DAYS}"
    sync "${ARCHIVE_MODEL}" "${ARCHIVE_VARS}" "${ARCHIVE_PAST_DAYS}"
    check
    ;;
  "")
    sync "${FORECAST_MODEL}" "${FORECAST_VARS}" "${PAST_DAYS}"
    sync "${ICON_MODEL}" "${ICON_VARS}" "${PAST_DAYS}"
    check
    ;;
  *)
    echo "uso: $0 [--archive|--check]" >&2
    exit 2
    ;;
esac
