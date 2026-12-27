# Forecast Maturity Checks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** turn the issues that wait for data into checks that watch the data, run by themselves and
report, and fix the protocol of the final acceptance of the forecasts.

**Architecture:** a typed register (`forecast_checks.yaml`) is evaluated by pure code on facts read
from the database. The lab runner queues the mature checks through its ordinary queue. The same
states are read by the CLI, the MCP tool, the lab API and the page.

**Tech Stack:** Python 3.12, asyncpg, pydantic, pytest, React with Mantine, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-27-forecast-maturity-checks-design.md`

## Global Constraints

- No migration, no new schedule, no change to thresholds, scores or alerts.
- Minimum counts and targets come from `benchmark.yaml`: 30 events, 10 episodes, 90 %, 10 %, 3 days.
- `None` is "not measured". It is never written as zero nor as `waiting`.
- The lab role `limen_lab` reads everything and writes only its queue: checks MUST NOT write tables.
- New files, functions and JSON keys in English; texts for people in Italian and English.
- Reports go to `LIMEN_REPORTS_DIR` as `<name>.md` with `<name>.metriche.json`, whose top-level
  `outcome` is `GO`, `NO-GO` or `inconclusive`, plus an `evidence` block from `core/lab_evidence.py`.

## Review Focus

- A database that cannot be read: every state is `unknown`, the runner goes on (Task 1, Task 3).
- A comune with a day's score and no forecast: counted apart, not as "no alert" (Task 4).
- A quiet fact-checking day against a day that did not run (Task 2).
- An event corrected or marked duplicate after a report (Task 5: reads `elenca_corrette`).
- A replay presented as a live forecast (Task 5: separate section and key).

## Files

| File | Responsibility |
|---|---|
| `src/limen/config/forecast_checks.yaml` | the register |
| `src/limen/core/forecast_checks.py` | schema, facts, states. Pure |
| `src/limen/data/repos/forecast_checks_repo.py` | reads the facts |
| `src/limen/cli/forecast_checks.py` | `limen checks`, `limen fact-check-done`, `limen event-review` |
| `src/limen/core/quality_checks.py`, `src/limen/cli/quality_check.py` | the six repeating checks |
| `src/limen/core/forecast_acceptance.py`, `src/limen/cli/forecast_acceptance.py` | the acceptance |
| `frontend/src/components/lab/LabForecastChecks.tsx` | the list on the page |
| `docs/collaudo-previsioni.md` | the protocol |

### Task 1: The register and its states

Covers: FR-001, FR-002, FR-003, FR-006, FR-007, FR-019, FR-020, SC-001, SC-002.

**Interfaces, produced:**

```python
State = Literal["waiting", "mature", "running", "passed", "failed", "inconclusive", "unknown"]
class Check(BaseModel):   # id, issue, hazard, title/waits_for/criterion/next_step {it,en},
                          # ready: Ready, run: Run | None, every: "day"|"week"|"month"|None, outcome: Closed | None
class Ready(BaseModel):   # fact: str, at_least: int
@dataclass Facts: values: Mapping[str, int | None]
def register() -> Register
def evaluate(check, facts, last_run) -> CheckStatus   # state, value, needed, needs_decision, last_run
```

Facts: `comparable_days`, `limen_errors`, `explained_errors`, `fact_check_streak`, `glofas_v5_canary`,
`events_<hazard>`, `episodes_<hazard>`, `consistency_days`, `rain_days`, `measured_days`, `always`.

- [ ] Tests: `test_waiting_becomes_mature_on_the_exact_value`, `test_unreadable_fact_is_unknown`,
  `test_inconclusive_stays_in_the_register`, `test_repeating_check_never_passes`,
  `test_every_criterion_quotes_its_issue`.
- [ ] `lab.periodic_name` and `Corsa.every` accept `month` (`2026-12`).

### Task 2: The facts and the daily record

Covers: FR-002, FR-008, FR-013.1.

- `forecast_checks_repo.read_facts(today: date) -> Facts`: each fact in its own `try`, `None` if it fails.
- `limen fact-check-done --unattended --events N --searches N` writes
  `dataset_versions(source='fact_check', dataset='daily', version=<Italian day>)`. A second call the same
  day keeps `unattended` false if either call had it false.
- `limen event-review SLUG --ok | --wrong --note …` writes `source='event_review', dataset=SLUG`.
- [ ] Tests: streak of 7 with a gap, with an attended day, with today missing.

### Task 3: Queue, command, MCP, API

Covers: FR-004, FR-005, FR-009, FR-010, FR-011, SC-004, SC-005.

- `forecast-vs-bulletin` and `disagreements` write metrics and enter `core/lab.py`, with
  `quality-check` (`LIMEN_QUALITY_CHECK_`) and `forecast-acceptance` (`LIMEN_ACCEPTANCE_`).
- The runner calls `mature_runs(today)` where it reads the programme. A failure logs
  `forecast_checks.degraded` and queues the programme alone.
- `limen checks [--json] [--changed]`, `tool_checks_status`, `GET /api/lab/forecast-checks`: all three
  return `forecast_checks_repo.statuses()`.
- `--changed` compares with the states saved by the previous `scripts/refresh.sh`.
- [ ] Tests: queued once per period; the three surfaces return the same states.

### Task 4: The six repeating checks

Covers: FR-020, FR-021.

`limen quality-check` reads `LIMEN_QUALITY_CHECK_NAME`:
`forecast_consistency`, `missed_events`, `rain_bias`, `class_reliability`, `constant_alerts`, `territory_age`.
Each is a pure function in `core/quality_checks.py` from rows to a metrics dict, and a reader in the CLI.
`outcome` is `inconclusive` when the inputs are missing, else `GO`: these checks measure, they do not gate.

### Task 5: The acceptance

Covers: FR-012 to FR-017, SC-003.

`evaluate(inputs: AcceptanceInputs) -> AcceptanceResult` with one `lab_evidence.Criterion` per point of
FR-013, FR-014 and FR-015, combined by `lab_evidence.combine`.

- [ ] Tests: perfect forecast gives GO, random gives NO-GO, look-ahead gives NO-GO, few events give
  `inconclusive`, unreviewed sources give `inconclusive`.

### Task 6: The page

Covers: FR-010, FR-021. `LabForecastChecks` in the dashboard, above «Controlli programmati».

### Task 7: Protocol, skills, documents

Covers: FR-008, FR-011, FR-012, FR-018. The two skills, `docs/collaudo-previsioni.md`, the manual in both
languages, the rows of `CLAUDE.md`, the MCP tool count.

### Task 8: Closing the issues

Covers: FR-018, SC-004. After the merge and the first public export.
