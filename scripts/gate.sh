#!/usr/bin/env bash
# Il gate di Limen, uno solo: lo lanciano `make check`, l'agente gate-runner e chi sviluppa.
#
#   scripts/gate.sh          veloce: lint, tipi, test unitari, link, SPA e satellite/ se toccati
#   scripts/gate.sh full     prima di una PR: anche integrazione ed e2e, con la copertura della CI
#
# Le parti girano insieme e ognuna scrive il suo log: si vedono tutti gli errori, non il primo.
# Un «full» verde lascia una ricevuta legata al contenuto dei file, non al commit: la legge l'hook
# che apre le PR (.claude/hooks/pr_guard.py). SALTATO non è verde: niente ricevuta.
# Esce con 0 = verde, 1 = un errore, 3 = qualcosa di saltato.
set -uo pipefail

MODE="${1:-fast}"
case "$MODE" in
  fast | full) ;;
  -h | --help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) echo "uso: scripts/gate.sh [fast|full]" >&2; exit 2 ;;
esac

ROOT="$(git rev-parse --show-toplevel)" || exit 2
cd "$ROOT" || exit 2
UNIT_JOBS="${LIMEN_GATE_UNIT_JOBS:-6}"
DB_JOBS="${LIMEN_GATE_DB_JOBS:-4}"
TMPDIR="${TMPDIR:-/tmp}"
LOGS="$(mktemp -d "${TMPDIR%/}/limen-gate.XXXXXX")"
export COVERAGE_FILE="$LOGS/.coverage"

BASE="$(git merge-base HEAD origin/main 2>/dev/null || git merge-base HEAD main 2>/dev/null || true)"
CHANGED="$( { git diff --name-only ${BASE:+"$BASE"}; git ls-files --others --exclude-standard; } | sort -u)"
# Senza un main con cui confrontare, tutto conta come toccato.
touched() { [ -z "$BASE" ] || grep -qE "$1" <<<"$CHANGED"; }

names=()
pids=()
# Interrotto a metà non lascia in giro pytest e i suoi container.
stop() {
  local pid
  for pid in "${pids[@]:-}"; do
    [ "${pid:--}" = - ] || { pkill -TERM -P "$pid"; kill "$pid"; } 2>/dev/null
  done
  exit 130
}
trap stop INT TERM
run() {
  local name="$1"
  shift
  names+=("$name")
  ("$@") >"$LOGS/$name.log" 2>&1 &
  pids+=("$!")
}
skip() {
  names+=("$1")
  pids+=("-")
  printf '%s\n' "$2" >"$LOGS/$1.log"
}

spa() {
  local cmd="node node_modules/typescript7/bin/tsc -b && ./node_modules/.bin/eslint src --max-warnings=0 && ./node_modules/.bin/vitest run && ./node_modules/.bin/vite build --logLevel error"
  if command -v node >/dev/null && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 22 ]; then
    (cd frontend && sh -c "$cmd")
  else
    # node:22, mai alpine (rollup è glibc); --user, o la cache diventa di root.
    docker run --rm --user "$(id -u):$(id -g)" -v "$ROOT/frontend:/app" -w /app -e HOME=/tmp node:22 sh -c "$cmd"
  fi
}
satellite() {
  cd satellite && uv sync -q --frozen --group dev && uv run --no-sync ruff check . &&
    uv run --no-sync ruff format --check . && uv run --no-sync mypy src && uv run --no-sync pytest -q
}

spazi() {
  local hook failed=0
  for hook in end-of-file-fixer trailing-whitespace mixed-line-ending check-yaml check-toml check-merge-conflict; do
    uvx pre-commit run "$hook" --all-files || failed=1
  done
  return "$failed"
}

# --inexact: non toglie il gruppo `dl` (torch, 2,8 GB) a chi l'ha installato.
TREE=""
[ "$MODE" = full ] && { TREE="$(python3 .claude/hooks/receipts.py tree)" || exit 1; }
uv sync -q --all-groups --no-group dl --inexact || { echo "FAIL  uv sync"; exit 1; }

# Il job pre-commit della CI guarda ogni .py versionato, non solo src e tests.
PY="$(git ls-files --cached --others --exclude-standard '*.py' | while read -r f; do [ -f "$f" ] && echo "$f"; done)"
# shellcheck disable=SC2086
run ruff uv run --no-sync ruff check --output-format concise $PY
# shellcheck disable=SC2086
run formato uv run --no-sync ruff format --check $PY
run mypy uv run --no-sync mypy
run spazi spazi
run links uv run --no-sync python scripts/check_doc_links.py
if [ "$MODE" = full ]; then
  run unit env COVERAGE_FILE="$LOGS/.coverage.unit" uv run --no-sync pytest tests/unit -n "$UNIT_JOBS" \
    --dist loadfile -q --no-header --cov=limen --cov-report= --cov-fail-under=0
  if docker info >/dev/null 2>&1; then
    run integration env COVERAGE_FILE="$LOGS/.coverage.integration" uv run --no-sync pytest tests --ignore=tests/unit \
      -n "$DB_JOBS" --dist loadfile -q --no-header --cov=limen --cov-report= --cov-fail-under=0
  else
    skip integration "Docker non risponde: accendilo e rilancia"
  fi
else
  run unit uv run --no-sync pytest tests/unit -n "$UNIT_JOBS" --dist loadfile -q --no-header
fi
# Le stesse regole del job `changes` di ci.yml.
if touched '^(frontend/|\.github/workflows/)'; then
  if [ -d frontend/node_modules ]; then run spa spa; else skip spa "manca frontend/node_modules: npm ci in frontend/"; fi
fi
if touched '^(satellite/|\.github/workflows/ci\.yml)'; then run satellite satellite; fi

failed=0
skipped=0
report() { # nome esito
  local pytest_line
  pytest_line="$(grep -E '[0-9]+ passed' "$LOGS/$1.log" | tail -1 | tr -d '=')"
  printf '%-8s %s%s\n' "$2" "$1" "${pytest_line:+  ($(echo $pytest_line))}"
  [ "$2" = OK ] && return
  grep -E '^(FAILED|ERROR)|error(:| TS)|^E  |[Uu]nformatted|[Ww]ould (be )?reformat|→|^[^ ]+:[0-9]+:[0-9]+|✗|×|error: |AssertionError|TOTAL|Coverage failure' \
    "$LOGS/$1.log" | cut -c1-220 | tail -40 | sed 's/^/         /' || true
  [ "$2" = SALTATO ] && sed 's/^/         /' "$LOGS/$1.log"
  echo "         log: $LOGS/$1.log"
}
for i in "${!names[@]}"; do
  if [ "${pids[$i]}" = - ]; then
    skipped=1
    report "${names[$i]}" SALTATO
  elif wait "${pids[$i]}"; then
    report "${names[$i]}" OK
  else
    failed=1
    report "${names[$i]}" FAIL
  fi
done

if [ "$MODE" = full ] && [ "$skipped" = 0 ]; then
  if uv run --no-sync coverage combine -q "$LOGS"/.coverage.unit "$LOGS"/.coverage.integration >"$LOGS/coverage.log" 2>&1 &&
    uv run --no-sync coverage report --skip-covered >>"$LOGS/coverage.log" 2>&1; then
    report coverage OK
  else
    failed=1
    report coverage FAIL
  fi
fi

[ "$MODE" = fast ] && echo "gate veloce: integrazione e copertura non eseguite (scripts/gate.sh full)"
touched '^(docs/book/|frontend/)' && echo "solo in CI: il libro e la demo (docs.yml)"
touched '^(infra/docker/|pyproject\.toml$|uv\.lock$|frontend/package)' && echo "solo in CI: l'immagine dell'API (docker-pr)"
[ "$failed" = 1 ] && exit 1
[ "$skipped" = 1 ] && exit 3
if [ "$MODE" = full ]; then
  python3 .claude/hooks/receipts.py write gate "$TREE" || { echo "verde, ma senza ricevuta"; exit 3; }
fi
rm -rf "$LOGS"
