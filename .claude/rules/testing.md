---
paths:
  - "tests/**"
  - ".github/**"
  - "Makefile"
  - "pyproject.toml"
---

# Quality gate e test

Testo completo degli invarianti di cui `CLAUDE.md` tiene solo la riga breve:
la regola e il perché (misure, incidenti, issue). Vincolanti quanto la tabella.

| Topic | Rule |
|-------|------|
| Quality gates | `ruff check` + `ruff format` clean, `mypy --strict` clean, `pytest` green before commit. **The gate is `make check`** = `scripts/gate.sh full` (lint, format, types, unit and integration tests with coverage ≥ 80 %, doc links, the SPA and `satellite/` when touched); the parts run at the same time and every failure is listed. `scripts/gate.sh` alone is the quick one, without integration: 15 of the 21 red PR runs before 2026-12-28 were integration tests nobody had run locally. A skipped part is not green. A fix is proven by `scripts/red_green.sh <test>`: red on the old code because it was wrong, not because a name did not exist yet; green on the new. A pipe into `grep -q` under `pipefail` lies: grep leaves at the first match, the writer dies of SIGPIPE and the yes becomes a no (installer ports, 2026-12-28); write `grep -q … <<<"$(cmd)"`. In CI the gate is split so a slow suite cannot hide a lint failure (#90): `backend` runs lint + types + `tests/unit` as the fast gate on every PR, `integration` runs the whole suite with the coverage threshold, and `slow` runs the national-seed tests on `main` only. Tests marked `slow` are **deselected by default** (`addopts` carries `-m 'not slow'`) — run them with `uv run pytest -m slow`. An integration test that needs an AOI seeds **one** with `run_seed(only=[SEED_SMALL_AOI])`: seeding the twenty regions is ~312,000 cells and twenty minutes, and it is what kept the CI red from July to September without a single test actually failing. |
