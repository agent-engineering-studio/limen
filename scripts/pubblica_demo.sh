#!/usr/bin/env bash
# Pubblica la fotografia scritta da `limen export-demo --output DIR`: la
# controlla, la carica sulla Release `demo-data` con il `gh` dell'utente e
# avvia l'Action del sito. Con --prova si ferma prima di toccare GitHub.
set -euo pipefail

uso() {
  echo "uso: $0 [--prova] DIR" >&2
  exit 2
}

PROVA=0
DIR=""
for argomento in "$@"; do
  case "$argomento" in
    --prova) PROVA=1 ;;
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

read -r -p "Scrivi «pubblica» per mettere online questa fotografia: " risposta
[[ "$risposta" == "pubblica" ]] || { echo "annullato." >&2; exit 1; }

# `gh` sceglie il repository dalla cartella in cui gira.
cd "$RADICE"
if ! errore="$(gh release view demo-data --json tagName 2>&1 >/dev/null)"; then
  [[ "$errore" == *"release not found"* ]] || { echo "$errore" >&2; exit 1; }
  read -r -p "La Release demo-data non esiste. Scrivi «crea» per crearla: " risposta
  [[ "$risposta" == "crea" ]] || { echo "annullato." >&2; exit 1; }
  gh release create demo-data --title "Dati della demo" --latest=false \
    --notes "La fotografia dei dati letta dalla demo statica."
fi
gh release upload demo-data "$LAVORO/demo-data.tar.gz" --clobber
gh workflow run docs.yml --ref main
