#!/usr/bin/env bash
# La prova di una correzione: gli stessi test, rossi sul codice di prima e verdi su quello di ora.
#
#   scripts/red_green.sh tests/unit/test_x.py::test_caso [altri…]
#   scripts/red_green.sh frontend/src/__tests__/Mappa.test.tsx
#   LIMEN_BASE=<ref>   il codice «di prima» (default: dove il ramo lascia main)
#   LIMEN_REPEAT=<n>   quante volte dev'essere verde, per i bug intermittenti (default: 1)
#
# Il codice di prima sta in un worktree temporaneo, con i test di ora: la cartella di lavoro non
# si tocca. Un nome che prima non c'era (import, funzione, argomento) non è un rosso valido: dice
# che il codice è nuovo, non che era sbagliato. LIMEN_NAME_BUG=1 se il bug è proprio quello.
# Esce con 0 = prova riuscita, 1 = no, 2 = non eseguita.
set -uo pipefail

[ "$#" -gt 0 ] || { sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
ROOT="$(git rev-parse --show-toplevel)" || exit 2
cd "$ROOT" || exit 2
PYTHON="${LIMEN_PYTHON:-$ROOT/.venv/bin/python}"
BASE="${LIMEN_BASE:-$(git merge-base HEAD origin/main 2>/dev/null || git merge-base HEAD main)}" || exit 2

py=()
spa=()
for test in "$@"; do
  [ -e "${test%%::*}" ] || { echo "non esiste: ${test%%::*}" >&2; exit 2; }
  case "$test" in
    satellite/*) echo "satellite/ ha un ambiente suo: non gestito qui" >&2; exit 2 ;;
    frontend/*) spa+=("${test#frontend/}") ;;
    *) py+=("$test") ;;
  esac
done

if [ "${#py[@]}" -gt 0 ] && [ ! -x "$PYTHON" ]; then
  echo "manca $PYTHON: uv sync --all-groups, o LIMEN_PYTHON" >&2
  exit 2
fi

TMP="$(mktemp -d "${TMPDIR:-/tmp}/limen-red.XXXXXX")"
OLD="$TMP/prima"
cleanup() {
  git worktree remove --force "$OLD" 2>/dev/null
  rm -rf "$TMP"
}
trap cleanup EXIT
git worktree add -q --detach "$OLD" "$BASE" || exit 2
[ ! -d tests ] || { rm -rf "$OLD/tests" && cp -R tests "$OLD/tests"; }
if [ "${#spa[@]}" -gt 0 ]; then
  [ -d frontend/node_modules ] || { echo "manca frontend/node_modules: npm ci in frontend/" >&2; exit 2; }
  ln -s "$ROOT/frontend/node_modules" "$OLD/frontend/node_modules"
  rm -rf "$OLD/frontend/src/__tests__" && cp -R frontend/src/__tests__ "$OLD/frontend/src/__tests__"
fi

# Il pacchetto è installato «editable» sul codice di ora: PYTHONPATH mette davanti quello scelto.
pytest_in() { (cd "$1" && PYTHONPATH="$1/src" "$PYTHON" -m pytest -q --no-header -p no:cacheprovider "${py[@]}"); }
vitest_in() { (cd "$1/frontend" && ./node_modules/.bin/vitest run "${spa[@]}"); }

esito=0
# Solo le righe dell'errore: il sorgente e i log mostrati da pytest possono nominare le stesse parole.
nome_nuovo() {
  grep -E '^(E  |FAILED |TypeError|ReferenceError|Error: Element type is invalid)' "$1" | grep -v "'NoneType' object" |
    grep -E "(ImportError|ModuleNotFoundError|NameError|ReferenceError): |AttributeError: .*(has no attribute|does not have the attribute)|unexpected keyword argument|is not a function|Element type is invalid" >/dev/null
}

check() { # nome comando
  local name="$1" fn="$2" code n
  "$fn" "$OLD" >"$TMP/rosso.log" 2>&1
  code=$?
  # pytest esce con 1 solo per test falliti; vitest anche per un file che non si carica.
  if [ "$code" -eq 1 ] && grep -qE '[1-9][0-9]* failed' "$TMP/rosso.log" &&
    ! grep -qE 'Failed Suites|^(.*, )?[1-9][0-9]* errors? in ' "$TMP/rosso.log" &&
    { [ -n "${LIMEN_NAME_BUG:-}" ] || ! nome_nuovo "$TMP/rosso.log"; }; then
    echo "ROSSO  $name sul codice di prima (${BASE:0:8}): giusto"
    grep -E '^E  |AssertionError|^FAILED' "$TMP/rosso.log" | cut -c1-200 | head -8 | sed 's/^/       /'
    verdi="$(grep -oE '[0-9]+ passed' "$TMP/rosso.log" | tail -1)"
    [ -z "$verdi" ] || echo "       attenzione: $verdi già sul codice di prima, quelli non provano niente"
  else
    echo "NO     $name sul codice di prima non fallisce per un'asserzione (uscita $code): non prova il bug"
    tail -15 "$TMP/rosso.log" | cut -c1-200 | sed 's/^/       /'
    esito=1
  fi
  for ((n = 1; n <= ${LIMEN_REPEAT:-1}; n++)); do
    if ! "$fn" "$ROOT" >"$TMP/verde.log" 2>&1; then
      echo "NO     $name sul codice di ora è rosso (giro $n)"
      tail -15 "$TMP/verde.log" | cut -c1-200 | sed 's/^/       /'
      esito=1
      return
    fi
  done
  if grep -qE '[1-9][0-9]* skipped' "$TMP/verde.log"; then
    echo "NO     $name: un test saltato non è verde"
    esito=1
    return
  fi
  echo "VERDE  $name sul codice di ora, ${LIMEN_REPEAT:-1} volte"
}
[ "${#py[@]}" -eq 0 ] || check pytest pytest_in
[ "${#spa[@]}" -eq 0 ] || check vitest vitest_in
exit "$esito"
