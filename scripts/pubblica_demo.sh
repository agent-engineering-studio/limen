#!/usr/bin/env bash
# Pubblica la fotografia scritta da `limen export-demo --output DIR`: la
# controlla, la carica sulla Release `demo-data` con il `gh` dell'utente e
# avvia l'Action del sito. Con --prova si ferma prima di toccare GitHub; con --si
# non chiede conferma (scripts/refresh.sh). Alla fine aspetta che il sito mostri
# la fotografia nuova, e se non succede esce con errore.
set -euo pipefail

uso() {
  echo "uso: $0 [--prova | --si] DIR" >&2
  exit 2
}

PROVA=0
SI=0
DIR=""
for argomento in "$@"; do
  case "$argomento" in
    --prova) PROVA=1 ;;
    --si) SI=1 ;;
    -*) uso ;;
    *) [[ -z "$DIR" ]] || uso; DIR="$argomento" ;;
  esac
done
[[ -n "$DIR" ]] || uso
if [[ ! -f "$DIR/data/manifest.json" ]]; then
  echo "manca $DIR/data/manifest.json: esporta con 'limen export-demo --output $DIR'" >&2
  exit 1
fi
DATI="$(cd "$DIR/data" && pwd)"
RADICE="$(cd "$(dirname "$0")/.." && pwd)"

# Il python3 di macOS è troppo vecchio per il controllo.
if python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
  PYTHON=(python3)
else
  PYTHON=(uv run --project "$RADICE" --no-sync python)
fi

LAVORO="$(mktemp -d)"
trap 'rm -rf "$LAVORO"' EXIT
"${PYTHON[@]}" "$RADICE/scripts/verifica_demo.py" --crea-da "$DATI" \
  "$LAVORO/demo-data.tar.gz" "$LAVORO/estratto"

if [[ "$PROVA" == 1 ]]; then
  echo "prova: niente pubblicato."
  exit 0
fi

# Una domanda senza terminale resterebbe senza risposta.
conferma() { # conferma PAROLA DOMANDA
  [[ "$SI" == 0 ]] || return 0
  local risposta=""
  read -r -p "$2" risposta || true
  [[ "$risposta" == "$1" ]] || { echo "annullato." >&2; exit 1; }
}

campo() { "${PYTHON[@]}" -c 'import json, sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
SITO="${LIMEN_SITO:-https://agentengineering.it/limen}"
online() { curl -fsS -m 30 "$SITO/data/manifest.json?$(date +%s)" 2>/dev/null | campo "$1" 2>/dev/null; }

# `istantanea` è il dato più vecchio della fotografia, uguale in due fotografie
# della stessa mattina; `generato` è l'ora dell'esportazione, e le distingue.
nuova="$(campo istantanea <"$DATI/manifest.json")"
generato="$(campo generato <"$DATI/manifest.json")"
if [[ "$(online generato || true)" == "$generato" ]]; then
  echo "online: $SITO/ mostra già questa fotografia, con i dati $nuova"
  exit 0
fi
attuale="$(online istantanea || true)"
# Le due date sono in UTC e nello stesso formato: l'ordine alfabetico è quello del tempo.
if [[ -n "$attuale" && "$nuova" < "$attuale" ]]; then
  echo "online c'è già una fotografia più recente ($attuale) di questa ($nuova)." >&2
  exit 1
fi
# Con una persona davanti basta l'avviso di verifica_demo.py; da soli no.
if [[ "$SI" == 1 ]] && ! "${PYTHON[@]}" -c '
import sys
from datetime import UTC, datetime, timedelta
sys.exit(datetime.now(UTC) - datetime.fromisoformat(sys.argv[1]) > timedelta(hours=24))
' "$nuova"; then
  echo "la fotografia ha più di 24 ore ($nuova): non la pubblico da solo." >&2
  exit 1
fi

conferma pubblica "Scrivi «pubblica» per mettere online questa fotografia: "

# Nessuna chiamata resta appesa: `gh` non ha un limite di tempo suo.
# shellcheck source=entro.sh
. "$RADICE/scripts/entro.sh"
gh() { entro "${LIMITE:-120}" gh "$@"; }

# `gh` sceglie il repository dalla cartella in cui gira.
cd "$RADICE"
if ! errore="$(gh release view demo-data --json tagName 2>&1 >/dev/null)"; then
  [[ "$errore" == *"release not found"* ]] || { echo "$errore" >&2; exit 1; }
  conferma crea "La Release demo-data non esiste. Scrivi «crea» per crearla: "
  gh release create demo-data --title "Dati della demo" --latest=false \
    --notes "La fotografia dei dati letta dalla demo statica."
fi

# Torna l'indirizzo di un allegato, se è stato caricato per intero.
allegato() {
  gh release view demo-data --json assets \
    --jq ".assets[] | select(.name == \"$1\" and .state == \"uploaded\") | .apiUrl"
}
rinomina() { gh api -X PATCH "$1" -f name="$2" --silent; }

# Uno scambio interrotto si finisce adesso, prima di caricare: così sulla
# Release c'è sempre almeno un pacchetto intero.
if [[ -z "$(allegato demo-data.tar.gz)" ]]; then
  for nome in demo-data-nuovo.tar.gz demo-data-vecchio.tar.gz; do
    rimasto="$(allegato "$nome")"
    if [[ -n "$rimasto" ]]; then
      rinomina "$rimasto" demo-data.tar.gz
      break
    fi
  done
fi
avanzo="$(allegato demo-data-vecchio.tar.gz)"
[[ -z "$avanzo" ]] || gh api -X DELETE "$avanzo"

# Il caricamento dura un quarto d'ora: con un altro nome, se cade resta il
# pacchetto di prima.
mv "$LAVORO/demo-data.tar.gz" "$LAVORO/demo-data-nuovo.tar.gz"
LIMITE=3600 gh release upload demo-data "$LAVORO/demo-data-nuovo.tar.gz" --clobber
nuovo="$(allegato demo-data-nuovo.tar.gz)"
[[ -n "$nuovo" ]] || { echo "il pacchetto caricato non si trova sulla Release." >&2; exit 1; }
vecchio="$(allegato demo-data.tar.gz)"
[[ -z "$vecchio" ]] || rinomina "$vecchio" demo-data-vecchio.tar.gz
rinomina "$nuovo" demo-data.tar.gz
[[ -z "$vecchio" ]] || gh api -X DELETE "$vecchio"
gh workflow run docs.yml --ref main

echo "caricato: aspetto che il sito mostri la fotografia $nuova"
for _ in $(seq 1 "${LIMEN_SITO_TENTATIVI:-60}"); do
  if [[ "$(online generato || true)" == "$generato" ]]; then
    echo "online: $SITO/ con i dati $nuova"
    exit 0
  fi
  sleep "${LIMEN_SITO_PASSO:-15}"
done
echo "il sito non mostra ancora la fotografia nuova: guarda l'Action «docs»." >&2
exit 1
