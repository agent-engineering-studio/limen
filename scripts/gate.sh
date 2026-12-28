#!/usr/bin/env bash
# Il gate di Limen, uno solo: lo lanciano `make check`, l'agente gate-runner e chi sviluppa.
#
#   scripts/gate.sh          veloce: ruff, formato, mypy, test unitari, link, SPA se toccata
#   scripts/gate.sh full     prima di una PR: anche l'integrazione, con la copertura della CI
#
# Le parti girano insieme e ognuna scrive il suo log: si vedono tutti gli errori, non il primo.
# SALTATO non è verde.
# Esce con 0 = verde, 1 = un errore, 3 = qualcosa di saltato.
set -uo pipefail

MODE="${1:-fast}"
case "$MODE" in
  fast | full) ;;
  -h | --help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) echo "uso: scripts/gate.sh [fast|full]" >&2; exit 2 ;;
esac

ROOT="$(git rev-parse --show-toplevel)" || exit 2
cd "$ROOT" || exit 2
UNIT_JOBS="${LIMEN_GATE_UNIT_JOBS:-6}"
DB_JOBS="${LIMEN_GATE_DB_JOBS:-4}"
TMPDIR="${TMPDIR:-/tmp}"
LOGS="$(mktemp -d "${TMPDIR%/}/limen-gate.XXXXXX")"
export COVERAGE_FILE="$LOGS/.coverage"

BASE="$(git merge-base HEAD origin/main 2>/dev/null || git merge-base HEAD main 2>/dev/null || echo HEAD)"
CHANGED="$( { git diff --name-only "$BASE"; git ls-files --others --exclude-standard; } | sort -u)"
touched() { grep -qE "$1" <<<"$CHANGED"; }

names=()
pids=()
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
  local cmd="node node_modules/typescript7/bin/tsc -b && ./node_modules/.bin/eslint src --max-warnings=0 && ./node_modules/.bin/vitest run"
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

PY_DIRS="src tests"
[ -d .claude/hooks ] && PY_DIRS="$PY_DIRS .claude/hooks"
uv sync -q --all-groups --no-group dl --inexact || { echo "FAIL  uv sync"; exit 1; }

# shellcheck disable=SC2086
run ruff uv run --no-sync ruff check --output-format concise $PY_DIRS
# shellcheck disable=SC2086
run format uv run --no-sync ruff format --check $PY_DIRS
run mypy uv run --no-sync mypy
run links uv run --no-sync python scripts/check_doc_links.py
if [ "$MODE" = full ]; then
  run unit env COVERAGE_FILE="$LOGS/.coverage.unit" uv run --no-sync pytest tests/unit -n "$UNIT_JOBS" \
    --dist loadfile -q --no-header --cov=limen --cov-report= --cov-fail-under=0
  # Un disco lento non è un errore del codice: lo si dice prima dei test.
  if docker info >/dev/null 2>&1; then
    run integration env COVERAGE_FILE="$LOGS/.coverage.integration" uv run --no-sync pytest tests/integration \
      -n "$DB_JOBS" --dist loadfile -q --no-header --cov=limen --cov-report= --cov-fail-under=0
  else
    skip integration "Docker non risponde: accendilo e rilancia"
  fi
else
  run unit uv run --no-sync pytest tests/unit -n "$UNIT_JOBS" --dist loadfile -q --no-header
fi
if touched '^frontend/'; then
  if [ -d frontend/node_modules ]; then run spa spa; else skip spa "manca frontend/node_modules: npm ci in frontend/"; fi
fi
if touched '^satellite/'; then run satellite satellite; fi

failed=0
skipped=0
report() { # nome esito
  printf '%-8s %s\n' "$2" "$1"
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

if [ "$MODE" = full ] && [ -f "$LOGS/.coverage.integration" ]; then
  if uv run --no-sync coverage combine -q "$LOGS"/.coverage.unit "$LOGS"/.coverage.integration >"$LOGS/coverage.log" 2>&1 &&
    uv run --no-sync coverage report --skip-covered >>"$LOGS/coverage.log" 2>&1; then
    report coverage OK
  else
    failed=1
    report coverage FAIL
  fi
fi

[ "$failed" = 1 ] && exit 1
[ "$skipped" = 1 ] && exit 3
rm -rf "$LOGS"
