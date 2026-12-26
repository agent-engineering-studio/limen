---
paths:
  - "src/limen/core/lab*.py"
  - "src/limen/core/parameter_promotion.py"
  - "src/limen/core/event_corrections.py"
  - "src/limen/config/lab_*.yaml"
  - "src/limen/config/parameter_promotion.yaml"
  - "src/limen/config/catalogo_verita.yaml"
  - "src/limen/cli/lab*.py"
  - "src/limen/cli/active_health.py"
  - "src/limen/cli/prospective_shadow.py"
  - "src/limen/cli/benchmark.py"
  - "src/limen/cli/catalogo_verita.py"
  - "src/limen/lab_agents/**"
  - "src/limen/lab_api/**"
  - "src/limen/data/repos/lab_*.py"
  - "src/limen/data/repos/event_corrections_repo.py"
  - "src/limen/data/repos/catalogo_verita_repo.py"
  - "src/limen/data/repos/verifiche_eventi_repo.py"
  - "src/limen/api/jobs/raccolta_eventi.py"
  - "src/limen/core/truth_quality.py"
  - "src/limen/core/catalogo_verita.py"
  - "src/limen/core/active_rule.py"
  - "src/limen/core/alert_rule_search.py"
  - "src/limen/core/analogs.py"
  - "src/limen/core/benchmark.py"
  - "src/limen/core/prospective_shadow.py"
  - "src/limen/config/truth_quality.yaml"
  - "src/limen/cli/analogs.py"
  - "src/limen/cli/backtest*.py"
  - "src/limen/cli/campaign_report.py"
  - "src/limen/cli/migrate.py"
  - "src/limen/cli/planner_report.py"
  - "src/limen/cli/raccolta_eventi.py"
  - "src/limen/cli/truth_audit.py"
  - "src/limen/cli/tune_alert_rule.py"
  - "src/limen/cli/worker.py"
  - "src/limen/data/repos/candidati_eventi_repo.py"
  - "src/limen/data/repos/esperimenti_repo.py"
  - "src/limen/data/repos/landslide_events_repo.py"
  - "src/limen/data/migrations/*lab_*.sql"
  - "src/limen/data/migrations/128_event_corrections.sql"
  - "src/limen/ml/feature_store.py"
  - "src/limen/ml/shadow.py"
  - "src/limen/data/migrate.py"
  - "src/limen/cli/production_check.py"
  - "src/limen/cli/eo_quality_report.py"
---

# The lab: truth catalogue, decider, parameters, planner, campaigns

Full text of the invariants of which `CLAUDE.md` keeps only the short row:
the rule and the why. As binding as the table. The decider and the objectives
have more detail in `.claude/rules/llm.md`.

| Topic | Rule |
|-------|------|
| An experiment cannot rewrite its own yardstick | The truth tables (`verifiche_eventi`, `landslide_events`, `candidati_eventi`) are written by `limen_lab_agents` (migration 125, the `lab-agents` role: raccolta eventi from the press), **never** by `limen_lab` (`lab`, `lab-api`, where measurements and decisions run): `limen_lab` may only append to the `event_corrections` overlay (INSERT, via `lab_correct_event` behind `LAB__ADMIN_TOKEN` or the CLI, each a `lab_actions` row), never touch the originals. `limen_lab_agents` reads no personal data (Telegram, sensor registrants: revoked) and needs `DB__LAB_AGENTS_PASSWORD`; `lab-agents` refuses to start as the owner unless `LAB__AGENTS_ALLOW_OWNER=true`. |
| Event corrections are an overlay, never an UPDATE | The AI fixes the truth catalogue (duplicate, comune, date, source `independent`) by appending to `event_corrections` (migration 128, INSERT only, with actor and reason): `build_catalogue` applies the latest correction per (event, field) on top of the untouched originals, and reports applied / superseded / no-effect / orphaned ones. A revert is a new correction. The catalogue's consumers (benchmark, rule search, prospective shadow, active-health, truth audit, analogs) read through `build_catalogue`; |
| Promotion: deterministic gates, the AI decides inside them | No users (#69), so no human decisions: the **lab's AI decider** (`limen-lab-decider` in `lab-agents`) accepts/rejects planner proposals, gives GO/NO-GO on finished experiments and activates parameter versions (only with `LAB__APPLY`). The existing gate runs first — proposal recheck + daily cap, `lab_review` with GO (only for runs whose metrics declare a gate: a pure measurement needs no GO/NO-GO), `parameter_promotion.decide` — and a failed gate is an automatic `reject`/`no_go` **without a model call** — for an experiment `no_go` only when a declared gate says no, `inconclusive` (migration 133) when the evidence is missing: the model never GOes or activates where the gate fails, and never touches scores. A doubtful positive (confidence under `min_confidence`) is `hold`, never a terminal reject: nothing changes and the subject comes back after `hold_cooldown_hours` (`config/lab_decider.yaml`). It **never overwrites a human decision** (re-reads the subject, writes GO/NO-GO only `WHERE decisione IS NULL`, re-reads a version's status). Every decision lands in `lab_ai_decisions` (131) — written before its action, closed after (`executed`) — with rationale, gate, the model that actually answered (from `spesa_llm`) and outcome (`confirmed`/`reverted`; a run failed for infrastructure stays pending; `outcome_self_assessed` when the decider judges itself), which feed its next prompts — including the deterministic runner's activate/reject/hold on parameters (`lab-runner:gate`, no model, only via the SECURITY DEFINER `lab_ai_decisions_runner`). V1 stays the fallback; a human can still override from `limen lab …`. ML models are outside it: `limen train` sets `gate_validazione`, `limen backtest` with `LIMEN_BACKTEST_CHALLENGER` sets `promoted`, and **MLflow stage transitions stay manual** (`mlflow models transition-stage`): neither the decider nor any job performs them. → `.claude/rules/llm.md` |
| Lab parameters: propose, validate, authorize (#880) | The lab **proposes** a parameter version (`lab_parameter_versions`, migration 111); `core/parameter_promotion.decide` **validates** it against `config/parameter_promotion.yaml` (typed limits, gate GO, one change per hazard per week, prospective shadow evidence with enough episodes); `LAB__APPLY` (default **false**) or `limen lab params approve` **authorizes**. Off ⇒ every decision is audited as `dry_run`. The prospective shadow must show a real gain (more lead recall, or equal recall with fewer alarms) at a load within `prospective.load_tolerance` of the reference. Activation, rollback and reject go only through the `SECURITY DEFINER` functions of migration 129/130 (`lab_params_activate` re-checks gate GO, prospective evidence against the current active version, the compare-and-swap and, since 130, that an `alert_rule` aggregates with `day` (LP002), in the database; since 135 it also re-checks the YAML's typed limits from `lab_parameter_limits` — refilled from the YAML by `sync_parameter_limits` (only `limen migrate` and `limen-core` start), read-only to the lab, which holds instead of activating when they differ from its YAML — closing an out-of-limits, unknown-key or non-`day` version as `rejected` with its audit row (it returns `rejected`, no longer LP002), and refusing everything (LP002) when the table has no limits; `lab_params_reject` writes its own audit row like activation and rollback; `limen_lab` has no UPDATE on the versions); `limen lab params rollback` is the kill switch, and `active-health` rolls back **by itself** (also with `LAB__APPLY=false`) after `rollback.min_days`, resetting the restored version's `activated_at`. The active `alert_rule` feeds the per-comune alert (see the row below; ADR in `docs/architecture.md`). |
| Lab runs live in a typed space; the planner only proposes (#870) | Every lab run is validated against `config/lab_spazio.yaml` (closed set of variables per command, with type, range, step, unit and rules), not just a `LIMEN_*` prefix. An AI planner's `ExperimentRequest` goes through `core/lab_broker` (kinds, regions, window ending two days before **the sealed period**, only numeric `planner: true` knobs that change the model, never the measuring protocol) and lands in `lab_proposte`; three paths turn it into a run: `LAB__PLANNER_ENQUEUE` (default **false**), the **AI decider** (`limen-lab-decider`, same gate) — these two share **one** daily cap, `max_enqueued_per_day` in `config/lab_planner.yaml` — or `limen lab proposals accept` (operator, no cap), re-checking space and open holdouts at acceptance. No tool to enqueue, no shell/SQL/URL/path for the model. |
| The lab planner reads numbers, not text, and runs by hand (#870) | `limen lab plan` (role `Planner`, through the gateway and the monthly cap) gets only `core/lab_planner.evidence_of`: numeric metrics (code keys only) and planner knobs of finished runs that pass the space, **never** names, descriptions, reports, or runs ending after `last_day_before(sealed)`. Provider down / budget / off-contract ⇒ no new run, the static programme goes on; `breaker` in `config/lab_planner.yaml` stops calls after repeated failures. Every session is a `lab_planner_sessions` row; `--baseline` is the non-AI comparison with its own daily cap and **never** enqueues by itself (the AI decider may accept its proposals too, **blind** to who proposed them; its rejects are counted apart as `rejected_by_ai`). It runs in `lab-agents` only, once a day at `LAB__PLANNER_HOUR_UTC` (one hazard per day in rotation) and honouring the lab pause; every other container sets `LAB__PLANNER_ALLOWED=false`. Dollars never stay in session errors. |
| Lab campaigns spend a fixed budget rung by rung, on calibration only (#876) | `limen lab campaign` runs limen-ml's successive halving (`limen_ml.fidelity`) over one planner knob's grid, with rungs from `config/lab_campaigns.yaml`: nested region-years, **inside the catalogue's calibration period and before the sealed one**, or the ladder is refused (`HoldoutExposedError`). Runs go through `lab_broker` (re-checking the sealed period at every rung) and the ordinary queue. The lab runner advances campaigns after every run, as `limen_lab` (`lab_campaigns`, `lab_campaign_runs`, migration 115). A subset with no events, or with no threshold under the load cap, is not measured, never a zero recall; a changed YAML stops a running campaign instead of mixing configs. `--strategy random` is the same-budget standard search for comparison. Started from the worker (`limen_lab` advances campaigns, never creates them); cancelling one never annuls a run another running campaign reuses. A campaign measures only: no threshold, YAML or active parameter changes. |
| The lab works toward the epics' objectives | `config/lab_objectives.yaml` turns the targets of #345/#712/#713/#714/#850 into ordered stages, each read from the metric keys of one lab command, on production or the catalogue's test period only (a test-period replay counts only with **exactly** the stage's variables, i.e. the programme entry's: a planner run is never official; production counts through the `*_gated` shares, `None` where the check itself is inconclusive). `core/lab_objectives.progress` gives latest, best, gap and status from finished runs («not measured» is `None`, never 0); the planner gets the objective in its question and the gap as numbers **computed only from replays ending before the sealed period** (a run without a replayed window — production-check, weather-equivalence — never counts, sealed period or not; without such runs it is `not_measured`), the decider as context, `#/lab` and `GET /api/lab/objectives` show it. Objectives orient, they **never loosen** a gate, cap or the sealed period. → `.claude/rules/llm.md` |
| The lab's write tools have their own token | The `lab_*` write tools of the `limen-lab` MCP server (`lab_add`, `lab_cancel`, `lab_retry`, `lab_decide`, `lab_params_approve`, `lab_params_rollback`, `lab_pause`, `lab_resume`, `lab_correct_event`) require `LAB__ADMIN_TOKEN`, read through `Settings`, **never** falling back to `MCP_ADMIN_TOKEN`: enabling `limen-ops` admin must not enable alert-parameter writes. Unset ⇒ disabled (fail-closed). Every action, refusals included, is a `lab_actions` row; the pause is a row of `lab_control` (migration 127) and stops new queue runs and the planner, not the public-service texts. |
