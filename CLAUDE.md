# Limen — Claude Code project guide

> 🔴 **NUOVA MACCHINA / NUOVA SESSIONE: leggi prima [`docs/HANDOFF.md`](./docs/HANDOFF.md)**
> — stato corrente, cosa correggere dopo la migrazione su server dedicato
> (path assoluti in `.env`, Docker/PostGIS x86), lavoro in sospeso, e il
> contenuto delle memorie locali di Claude (che NON si trasferiscono col repo).

> AI multi-factor landslide-risk monitoring for the Italian territory.
> Pilot: **Puglia + Basilicata**. Current state: **implementation
> complete (0.6.0-impl-complete) — entering formal testing**.
> V1 prototype (Phases 0–8) + V1.5 in-situ IoT (Phase 9) + V2 ML
> stack (Phase 10) + KG grounding (Phase 11) + Flood / DEM / CORINE / Geological / SHAP-backed ML
> component breakdown / EFFIS bulk fallback / official ISTAT seed
> AOIs / static PMTiles overlays. Every scoring component
> (S/M/E/F/H/K) has at least one tested opt-in data-feed pipeline;
> the deterministic V1 engine remains the production champion.
> Next session opens the formal test cycle. See `README.md`,
> `docs/ml.md`, `docs/grounding.md`.

---

## Deployment context (mandatory)

- **Target**: self-hosted VPS + Docker containers. **No cloud providers** — no
  AWS, no Azure, no GCP. Stored in memory as `deploy-target`.
- **Database**: PostgreSQL 16 + PostGIS, containerised in production.
  **Neon** is allowed only for dev/test branches.
- **Object storage**: `filesystem` (volume mount) or `s3`-compatible
  (MinIO sidecar, R2, B2 — via
  `OBJECT_STORE__ENDPOINT_URL`). Never AWS SDK calls. Never Azure Blob.

---

## Locked invariants (never violate)

Every invariant has a row here. The long ones keep only the rule: the full
text and the *why* (measurements, incidents, issues) live in
`.claude/rules/<area>.md`, loaded automatically when a matching file is
touched. They bind just the same — a row ending in `→ .claude/rules/x.md`
means **read that file before changing anything the row covers**, also when
the change starts from a file outside its `paths:`. A new invariant gets a
short row here and its reasoning there.

| Topic | Rule |
|-------|------|
| Language | Python 3.12+, `uv` for everything (`uv sync`, `uv run`). |
| Layout | `src/limen/...`, package = `limen`. Tests in `tests/`. |
| License | **EUPL-1.2** dal 2026-10-11 (fino a `v0.6.0-impl-complete` il codice era Apache-2.0, e quelle versioni restano tali). Contributi esterni solo con il CLA di `CONTRIBUTING.md`: è ciò che tiene aperta la doppia licenza. |
| DB access | `asyncpg` + the PostGIS hex-EWKB codec in `limen.data.db`. **No ORM.** |
| Migrations | Plain SQL in `src/limen/data/migrations/NNN_*.sql`, applied by `limen.data.migrate`. Tracked with SHA-256 checksums. **NEVER edit an applied migration** — add a new file. Comments count: even a comment-only change breaks the checksum. |
| Object store | Use the `ObjectStore` Protocol only. Never `import boto3` in app code. The factory in `limen.data.object_store.factory` is the only place that picks a backend. |
| Settings | `pydantic-settings` with `env_nested_delimiter="__"`. New env vars go through `limen.config.settings.Settings`. |
| LLM | Resolver order: Anthropic → OpenAI → Foundry → **llama.cpp**. A cloud key wins over the local engine unless `LLM__PROVIDER` overrides. **This host runs no local LLM**: `lab-agents` calls a cloud API directly — Claude by default (`LLM__PROVIDER=anthropic`), OpenAI as the alternative (`LLM__PROVIDER=openai`, per-role models from `LLM__OPENAI_ROLE_MODELS`: Haiku roles → `gpt-6-luna`, Sonnet roles → `gpt-6.2-sol`). The llama.cpp/gateway path stays supported in code. Ollama needs `LLM__PROVIDER=ollama`. `LLM__LOCAL_ONLY=true` (#878) never reaches a cloud, keys or not. → `.claude/rules/llm.md` |
| Scheduling | `pg_cron` is optional. The same job must work via APScheduler when pg_cron is absent (Neon). |
| Logging | `structlog.get_logger(__name__)` via `limen.core.logging.get_logger`. **Never `print`.** |
| Geometry CRS | All geometries stored in EPSG:4326. Compute distances/areas in EPSG:3035 (LAEA Europe). |
| Quality gates | `ruff check` + `ruff format` clean, `mypy --strict` clean, `pytest` green before commit. **The gate is `make check`** = `scripts/gate.sh full` (coverage ≥ 80 %, integration included); `scripts/gate.sh` is the quick one. `slow` tests are deselected by default (`uv run pytest -m slow`). An integration test that needs an AOI seeds **one**: `run_seed(only=[SEED_SMALL_AOI])`, never the twenty regions. → `.claude/rules/testing.md` |
| External HTTP | All outbound calls go through `limen.integrations._http` (`fetch_with_retry`; `call_with_retry` for streamed large downloads). A library's own retry is never used. The per-library exceptions (CDSE/GDAL, `cdsapi`, `dpc-radar`) are listed in the rule file. → `.claude/rules/integrations.md` |
| Degradation | Read-only operations that miss external sources return a *neutral result* (`None`, `[]`, `{}`) and log `integration.degraded` — they MUST NOT raise. Writes do raise. |
| Il bootstrap statico è idempotente sul **costo** | `bootstrap_static_for_aoi` salta ogni passo la cui impronta (sorgente, numero di celle, `STEP_VERSION`) non è cambiata; chiave `(aoi_id, passo)`. Cambia la *formula* ⇒ bump di `STEP_VERSION`. Tutto passa da `scripts/load_static_data.sh`: **non aggiungere un'altra variante**. → `.claude/rules/integrations.md` |
| Idempotency (sync jobs) | Compute SHA-256 over canonical-JSON of the fetched payloads, look up `dataset_versions(source, dataset, version)`. If the version exists, **skip all writes**. |
| Scoring engine purity | `MultiFactorScoringEngine.score(bundle) -> RiskScore[ComponentBreakdown]` is a *pure* function: no DB, no network, no LLM. Assembling the bundle is a separate concern. |
| Magic numbers | All weights, thresholds, sigmoid/decay params and class cutoffs live in `src/limen/config/hazards/<hazard>.yaml`, each hazard with its own schema (`SCHEMA_BY_HAZARD`). **No hard-coded constants** in scoring code — tests prove it via YAML override. Only exception: Van Wagner's FWI coefficients, in the `fwi-chain` package. → `.claude/rules/scoring.md` |
| LLM is non-authoritative | ChatAgents (RiskAnalyst, Briefing) only *reformulate* the deterministic scoring engine's numeric output. **Never** alter `score` / `breakdown`. An invariance test (`test_llm_does_not_change_numeric_breakdown`) enforces this. Only `lab-agents` has a model: `core`, `api` and `mcp` run with `LLM__PROVIDER=none` and serve the deterministic text. The AI corrects only through logged paths — a parameter version through the gate, a fact through `event_corrections`, a text through `fedelta` — never a score, a class or an alert. → `.claude/rules/llm.md` |
| Prompts are per hazard, and no prompt means no prose | `has_narrative(hazard)` gates both LLM nodes: a hazard without its `<agent>.<hazard>.it.md` ships **without narrative**. The async briefing runs in `lab-agents` and re-narrates a region only on a class change or after `LLM__BRIEFING_MIN_HOURS`; the workflow's narrative nodes need a model, so `limen-core` (no `llm_factory`) never builds them. Both narrative roles run on the Haiku tier (`claude-haiku-5-5`, or `gpt-6-luna` on OpenAI). → `.claude/rules/llm.md` |
| Agents prompts in `*.it.md` | The chat agents, their prompts and the KG grounding live in **limen-agents** (`limen_agents.chat`, prompts in `limen_agents/chat/prompts/`, extra `chat`); `chat_agents/` and `agents/grounding/` here are thin adapters that keep Limen's names. A prompt changes in the library, never in Python source here. |
| Three roles, boundaries tested in CI (#884) | **`limen-core`** (`core`, container `limen-core`, `limen worker`): data, deterministic engines, forecasts, public alerts per comune, ML, migrations — **no AI**. **`limen-lab`** (`lab`, `lab-api`, `lab-agents`): all the AI inside Limen (agents on our own models live outside it, next row), the measurements, the decisions, the supervision — it never persists assessments nor dispatches alerts. `lab` and `lab-api` follow main through `lab-updater`; `lab-agents` runs core's image tag and changes only with the deploy (R39). **`limen`** (`api` + SPA): read-only; the only writes are `POST /api/contributi`, `POST /api/sensori/registrazione`, `POST /api/installazione/*`, `POST /a2a`. `tests/unit/test_service_boundaries.py` checks it from the source (AST, direct imports): endpoints import no collector or workflow outside `ALLOWED_LIVE_READS` (a list that can only shrink), core (worker, jobs, workflows, executors, `core` outside the lab, `ml`) and API import no `chat_agents`/`llm_factory`/`grounding`/`narrative_nodes`/`limen_agents.chat|llm`/`anthropic`/`openai` at runtime (only the deterministic briefing, its `has_narrative` gate, and the workflow's narrative branch, taken only with an LLM factory), the lab (its CLI, `core/lab*`, `lab_api`, `lab_agents` and the three AI jobs) imports no persist/dispatch executor, no workflow, no `notifications`. A failing test means fixing the code, not the list. |
| The satellite analysis is a separate service (#1052) | TerraMind runs in `satellite/` (own lock, container `limen-satellite`, off unless `LIMEN_SATELLITE=1`), called over local HTTP by `integrations/satellite_service.py` and only from the two MCP tools. Neither side imports the other. The outcome is `observed`, `not_observed` or `not_run`, never a silent zero; it reaches no score, alert, truth table or public page. The worst-case units are booked in the CDSE ledger before the start. |
| Dedicated agents live outside `limen` (#1049) | Agents on our own models are a **second MCP client**, in `dedicati/` with its own environment (Pydantic AI): read-only tools from a closed list per task, no database, no admin token, no cloud key, four mandatory limits (requests, tool calls, tokens, time). `limen` imports no agent framework. Node off ⇒ «not run», never «no hazard». No code yet: a task starts only with a GO from #1050. → ADR in `docs/architecture.md` |
| API has no business logic | Endpoints under `src/limen/api/endpoints/` only call the Phase-4 workflow or the Phase-1 repos. New behaviour goes in `agents/` or `core/`, never in route handlers. |
| DI not globals | Everything routes need is in `AppDependencies` injected via FastAPI `Depends()`. No `from limen.x import _GLOBAL_THING` inside endpoints. `AppDependencies` has **no** LLM factory nor grounding: those live in `LabAgentsDependencies` (`limen.lab_agents.dependencies`), built only by `lab-agents`. |
| Three cadences, not thirteen schedules (#78) | **Hourly** (`limen-core`): V1 only, persistence, `comune_alerts` and alerts, no LLM, no shadow. **Asynchronous** (`briefing_enrichment`, in `lab-agents`): narrative into `spiegazioni_regione`, never onto `risk_assessments`/`latest_risk`. **Nightly** (`limen-core`): shadow, drift, retrain, partitions, retention — produces, never persists assessments nor alerts. The **measurements** (verifiche, shadow report, benchmark, prospective shadow, active-health) are periodic entries of the lab queue (`every:` in `lab_programma.yaml`), not core jobs. Per-cell forecast and forecast alerts run on **cron** hours (02/08/14/20); the per-comune forecast is dispatched by `forecast_history` right after it writes its rows. Reintroducing a standalone schedule makes it run twice. → `.claude/rules/scheduler.md` |
| APScheduler not pg_cron, **in the `limen-core` process** | Periodic jobs run via APScheduler in **`limen-core`** (`limen worker`), never in the API (`SCHEDULER__ENABLED=false` there). The jobs with a model (briefing, fedeltà, raccolta eventi, qualità dei dati at nightly + 3 h, planner, the weekly agent check `limen-live-eval`) run in **`lab-agents`** (`limen lab agents`), never in core. Both run at **one replica**: `_sweep_lock` and the briefing lock are in-process. Do not add a distributed lock. → `.claude/rules/scheduler.md` |
| Frontend = Vite (no Next.js), and **no user auth** | Vite + React + MapLibre, public read-only map. There is **no authentication** (epic #69) and none is to be reintroduced. The only privileged actions are a sweep (CLI, or MCP behind `MCP_ADMIN_TOKEN`), the install page's downloads (`INSTALLAZIONE__TOKEN`) and the lab's write tools (CLI, or the `limen-lab` MCP behind `LAB__ADMIN_TOKEN`). → `.claude/rules/frontend.md` |
| Two products, one codebase (#1066) | The public site (GitHub Pages, `VITE_DEMO=1`) has **every page** on static data; the Docker SPA has only the operational ones (map, regions, installation, weather, sensors, privacy) and links to the public site for the rest. The Docker build fails if a public page enters its bundle. Cycle and snapshot also run from the MCP container; **publication is host-only**, no GitHub token in a container. → `.claude/rules/frontend.md` |
| Tile pipeline | `mv_latest_risk` is a **plain view** (one row per cell and hazard) despite the prefix; the materialised one is `mv_comune_risk`. **Always refresh it via `refresh_mv_latest_risk()`**, never `REFRESH MATERIALIZED VIEW` directly. → `.claude/rules/tiles.md` |
| Engine registry is 2-D | Engines are registered per **(hazard, implementation)** in `core/scoring/registry.py`. A new hazard = a factory + `config/hazards/<hazard>.yaml` + its schema, nothing else. `resolver.py` degrades to the V1 baseline on any V2 failure, never raising. → `.claude/rules/scoring.md` |
| Breakdown is per hazard | `RiskScore` is generic over a `HazardBreakdown` subclass with a **covariant** TypeVar; `ScoringEngine` is `Protocol[BreakdownT_co]`. PEP 695 syntax is **not** usable here (UP046 is suppressed on purpose). → `.claude/rules/scoring.md` |
| Consumers read breakdowns through projections | `CellRiskRecord` carries `breakdown: AnyHazardBreakdown`, never flattened components. Hazard-agnostic code asks the breakdown: `components()`, `factors_payload()`, `predisposition()`, `measured()`, `segnali()`. Adding a hazard touches none of them. → `.claude/rules/scoring.md` |
| «Non misurato» non è «nessun pericolo» | Un'integrazione degradata dà un neutro che per un motore moltiplicativo è **zero**, indistinguibile da una cella calma: è l'unico errore in direzione rassicurante. Risponde il breakdown con `measured()`; il flag viaggia su `risk_assessments.measured` / `latest_risk.measured` (NULL = misurato), sale nelle tile e nel rollup per comune, ed **esce dall'indice di attenzione**. Niente di misurato ⇒ `attention` è `None`, mai 0. Sulla mappa è lo stesso grigio delle celle non valutate. → `.claude/rules/scoring.md` |
| `flood_forecast` ≠ the flood hazard | The `flood_forecast` YAML block and `ENABLE_FLOOD_FORECAST` tune the **hydrology component H of landslide scoring**. The flood **hazard** is a separate engine with its own `flood.yaml`. They share `FloodForecastFetchExecutor` (opt-in for landslide, mandatory for flood). → `.claude/rules/flood.md` |
| Flood: `susceptibility × max(pluvial, fluvial)` | A **maximum**, not a sum, and susceptibility **multiplies**. An unmapped cell gets `susceptibility.unmapped`, not zero: "not studied" is not "not floodable". → `.claude/rules/flood.md` |
| Flood signals are per node, never one per AOI | `per_node=True` on the snapped 0.1° lattice; the fluvial ratio divides by **that node's own** reference flow (`glofas_riferimento`, filled by the nightly step within the day's GloFAS budget — the sweep only reads). No reference ⇒ `None`. The **AOI-level** scalars keep their old definition: they feed landslide H, and moving them moves the V1 champion without a backtest. → `.claude/rules/flood.md` |
| Flood: the threshold's window is the window fetched | `pluvial.window_hours` is the `horizon_hours` fetched. Unknown soil moisture damps at the **midpoint**. Rain already fallen counts: `max(forecast, observed + forecast over the hours left)`, observed from the DPC radar accumulation with the corrupted-frame check. → `.claude/rules/flood.md` |
| Hazard is a dimension | `hazard_type` (`landslide`, `flood`, `wildfire`) is on `risk_assessments`, `model_runs`, `norm_stats`, `training_samples` and both dedup ledgers. `HazardType`/`DEFAULT_HAZARD` in `limen.core.models.hazard` is the only place the default is written. Enabling a hazard = a row in `hazards`, not a DDL change. |
| Wildfire: the weather gates the score | `score = fwi_norm × (base + fuel·f + slope·s)`, weights summing to 1 — the terrain **modulates** the weather, never adds to it. → `.claude/rules/wildfire.md` |
| The FWI chain is per weather node | `fwi_state` is keyed by `(node_lon, node_lat, day)`, NUMERIC, on the **global** lattice of `build_snapped_nodes` (never `build_rain_nodes`). The step is `fwi.node_spacing_deg` in the YAML, not an env knob. A state older than `fwi.max_gap_days` is discarded. Retention must never delete past days. → `.claude/rules/wildfire.md` |
| Views pin the default hazard | Every consumer that counts cells filters on `hazard_type`. `v_risk_tiles` / `v_region_tiles` are pinned to `landslide`; the multi-hazard surface is `risk_at(z,x,y,hours_ago,hazard)`, the future is `forecast_at(z,x,y,p_horizon,p_hazard)` (PL/pgSQL with `EXECUTE`, on purpose). The SPA deliberately uses the view for the default hazard and the function for the others. → `.claude/rules/tiles.md` |
| Hot tables are partitioned | `risk_assessments` and `model_runs` are RANGE-partitioned by **UTC** day. Retention is `drop_expired_partitions()`, never `DELETE`. `ensure_partitions()` runs before a sweep writes (`limen-partitions`, registered unconditionally). Rows in a `*_default` partition are a bug. → `.claude/rules/db.md` |
| Risk palette: one ramp, **not colour-only**, verified on the dark ground | One five-class ramp for all three hazards, every colour paired with its Italian label and score range. `risk-colors.test.ts` enforces ≥ 1.5:1 luminance contrast for **every pair**, on the dark basemap, under normal and colour-blind vision. Hazard identity hues stay out of the ramp. → `.claude/rules/frontend.md` |
| Notifications = Strategy + safe gather | New channels implement `NotificationChannel` (see `notifications/base.py`). The dispatcher MUST run them via `asyncio.gather` with a `_send_safe` wrapper — one channel raising can NEVER abort the others or the workflow. |
| Alerts never invent figures | `AlertPayload.summary_it` is built deterministically from the AggregateAssessment. No LLM in the alert path. |
| Dedup is mandatory | Every dispatch path consults `alert_dispatches` via `cells_dispatched_within`. Repeat alerts for the same cell inside the window are suppressed. Per comune the ledger is keyed by `istat_code` (migrations 123/124, `forecast_dispatches` for the horizons): a comune goes out again the same day only if its **class** rises (`level_of` on the hazard's cutoffs), not on a higher value in the same class; a comune sent by the digest counts with its sent score, and Telegram subscribers are queued before this dedup and keep their own per-chat dedup, over the Italian day per comune (the forecast window for horizons). |
| The public alert can be per comune (#884) | After every sweep and every forecast run `limen-core` writes `comune_alerts` (migration 122): one row per (comune, hazard, Italian day, horizon 0/24/48/72) with the day value over **measured** cells only, the cutoff, the state and the parameter version (NULL = base). The rule is the active lab `alert_rule` version (also checked against the typed limits of `parameter_promotion.yaml`), else the base in `config/alert_rule.yaml`; any read failure or out-of-limit version falls back to the base (`lab_params.fallback`) and never stops the sweep. «Non misurato» is `value`/`alert` NULL, grey, never calm. `ALERT__LEVEL` (default **`cell`**) decides which layer is public: with `comune` no per-cell alert goes out, neither observed nor forecast. → ADR in `docs/architecture.md` |
| An experiment cannot rewrite its own yardstick | The truth tables (`verifiche_eventi`, `landslide_events`, `candidati_eventi`) are written by `limen_lab_agents` (the `lab-agents` role), **never** by `limen_lab` (`lab`, `lab-api`): it may only INSERT into the `event_corrections` overlay, through `lab_correct_event` (behind `LAB__ADMIN_TOKEN`) or the CLI, each a `lab_actions` row. `limen_lab_agents` reads no personal data; `lab-agents` refuses to start as the owner unless `LAB__AGENTS_ALLOW_OWNER=true`. → `.claude/rules/lab.md` |
| Event corrections are an overlay, never an UPDATE | The AI fixes the truth catalogue (only duplicate, comune, date, source `independent`) by appending to `event_corrections` (INSERT only, with actor and reason), never by touching the originals; a revert is a new correction. The catalogue's consumers (benchmark, rule search, prospective shadow, active-health, truth audit, analogs) read through `build_catalogue`. → `.claude/rules/lab.md` |
| Bot subscribers are not a dispatcher channel | Per-municipality Telegram subscribers (#838) are queued in `telegram_outbox` by the alert step **before** the operator dedup and the hourly cap, with their own per-chat dedup in `telegram_deliveries` (a higher class gets through, a dead message does not count); the bot in `limen worker` sends the queue. Do not move them into `NotificationDispatcher` or behind `cells_dispatched_within`. → `.claude/rules/notifications.md` |
| What waits for data is a check, not an open issue (#1048) | `config/forecast_checks.yaml` lists each question on the forecasts with the count it waits for, its lab run and its criterion. The lab queues a mature check once per period; an unreadable count is `unknown`, never «waiting» nor «passed». A check measures and never changes a threshold, a score or an alert; its outcome is written by a person in `closed`. The acceptance protocol is `docs/collaudo-previsioni.md`, fixed before any result. |
| V1 stays the baseline | The deterministic engine is **never removed** or weakened. It is the production champion until a ML challenger beats it on spatial-block CV + the §2.5 backtest (promotion gate in `limen.ml.promozione`: the CV half in `limen train`, hit rate / FAR / lead time from `limen backtest` with `LIMEN_BACKTEST_CHALLENGER`, the challenger alerting at the V1's cell-hour rate — #483). |
| Engine selection through Protocol | The workflow holds a `ScoringEngine` Protocol, never a concrete class. `SCORING__ENGINE=deterministic|ml` swaps engines without touching the workflow / API. |
| Shadow never mutates state | `ShadowChallengerExecutor` writes to `model_runs` only; `cell_results` / `assessment` / alerts remain authoritative to the champion. Persistence failures in the shadow are swallowed. |
| No spatial leakage | Training uses spatial-block CV (round-robin partition over a coarse degree grid). Random splits are forbidden — the feature store assigns `split_block` at extraction time. |
| Promotion: deterministic gates, the AI decides inside them | No users (#69), so the **lab's AI decider** (`limen-lab-decider` in `lab-agents`) accepts/rejects planner proposals, gives GO/NO-GO on finished experiments that declare a gate (a pure measurement needs none) and activates parameter versions (only with `LAB__APPLY`), always **after** the deterministic gate: a failed gate is an automatic `reject`/`no_go` without a model call. For an experiment, `no_go` only when a declared gate says no, `inconclusive` when the evidence is missing or a GO is doubtful; for a proposal or a version a doubtful positive is `hold`, never a terminal reject. The model never GOes or activates where the gate fails, never touches scores, **never overwrites a human decision**. Every decision is written to `lab_ai_decisions` before its action; the deterministic runner writes there only through `lab_ai_decisions_runner`. V1 stays the fallback; a human can override from `limen lab …`. ML models are outside it: **MLflow stage transitions stay manual**, neither the decider nor any job performs them. → `.claude/rules/lab.md`, `.claude/rules/llm.md` |
| Lab parameters: propose, validate, authorize (#880) | The lab **proposes** a version (`lab_parameter_versions`); `core/parameter_promotion.decide` **validates** it against `config/parameter_promotion.yaml`: typed limits, gate GO, one change per hazard per week, and a prospective shadow with enough episodes showing a real gain (more lead recall, or equal recall with fewer alarms) at a load within `prospective.load_tolerance`. `LAB__APPLY` (default **false** ⇒ audited as `dry_run`) or `limen lab params approve` **authorizes**. Activation, rollback and reject go only through the `SECURITY DEFINER` functions, each writing its audit row; activation re-checks gate, evidence and limits in the database; `limen_lab` has no UPDATE on the versions and only reads `lab_parameter_limits`, refilled only by `limen migrate` and `limen-core` start. No limits in the table ⇒ everything is refused; limits different from the YAML ⇒ the lab holds. An `alert_rule` aggregates only with `day`. `limen lab params rollback` is the kill switch, and `active-health` rolls back **by itself** after `rollback.min_days`, also with `LAB__APPLY=false`. → `.claude/rules/lab.md` |
| Lab runs live in a typed space; the planner only proposes (#870) | Every lab run is validated against `config/lab_spazio.yaml` (a closed set of typed variables per command). An AI planner's request goes through `core/lab_broker` (allowed kinds and regions, window ending two days before **the sealed period**, only numeric `planner: true` knobs that change the model, never the measuring protocol) and lands in `lab_proposte`. Only three paths turn it into a run: `LAB__PLANNER_ENQUEUE` (default **false**) and the AI decider, under **one** shared daily cap, or `limen lab proposals accept` (operator, no cap). Acceptance re-checks the space and the open holdouts. The model has no tool to enqueue and no shell/SQL/URL/path. → `.claude/rules/lab.md` |
| The lab planner reads numbers, not text, and runs by hand (#870) | The planner gets only `core/lab_planner.evidence_of`: numeric metrics (code keys only) and planner knobs of finished runs that pass the space, **never** names, descriptions, reports, or runs ending after `last_day_before(sealed)`. Provider down, budget or off-contract answer ⇒ no new run, the static programme goes on; `breaker` stops calls after repeated failures. Every session is a `lab_planner_sessions` row. `--baseline` has its own daily cap and **never** enqueues by itself; the decider judges proposals **blind** to who made them. It runs in `lab-agents` only, once a day on one hazard, within the monthly cap and honouring the lab pause; every other container sets `LAB__PLANNER_ALLOWED=false`. Dollars never stay in session errors. → `.claude/rules/lab.md` |
| Lab campaigns spend a fixed budget rung by rung, on calibration only (#876) | `limen lab campaign` runs successive halving over one planner knob with rungs from `config/lab_campaigns.yaml`, **inside the calibration period and before the sealed one**, or it is refused (`HoldoutExposedError`). Runs go through `lab_broker` (sealed period re-checked at every rung) and the ordinary queue. A subset with no events, or with no threshold under the load cap, is not measured, never a zero recall; a changed YAML stops the campaign. `limen_lab` advances campaigns, never creates them; cancelling one never annuls a run another campaign reuses. A campaign measures only: no threshold, YAML or active parameter changes. → `.claude/rules/lab.md` |
| The lab works toward the epics' objectives | `config/lab_objectives.yaml` turns the epics' targets into ordered stages, measured on production or the catalogue's test period only: a test-period replay counts only with **exactly** the stage's variables (a planner run is never official), production only through the `*_gated` shares (`None` where the check is inconclusive). «Not measured» is `None`, never 0. The planner sees the gap **computed only from replays ending before the sealed period**; a run without a replayed window never counts. Objectives orient, they **never loosen** a gate, a cap or the sealed period. → `.claude/rules/lab.md`, `.claude/rules/llm.md` |
| KG is advisory only | The knowledge-graph sidecar enriches briefings with citations; it NEVER alters numeric scoring. `BriefingAgent` launches the KG task concurrently with the LLM and accepts an empty result on any failure. KG-down ⇒ briefing still emits, scores unchanged. |
| KG short timeout | `KG__TIMEOUT_SECONDS` (default 3s) per call, wrapped in a defensive `asyncio.wait_for` by `GroundingService.ground()`. → `.claude/rules/llm.md` |
| KG cache by (region, mechanism) | Same `(region, mechanism)` inside the TTL ⇒ same cached citations; empty results are cached too. → `.claude/rules/llm.md` |
| EFFIS is MapServer, not GeoServer | `maps.effis.emergency.copernicus.eu/gwis` is a **MapServer** CGI: GeoServer habits fail silently or kill the connection. Layer `nrt.ba.poly`, bbox request, dates filtered client-side. A sync that returns zero is a client bug, not missing credentials. The client is the `effis-client` package; retry and degradation stay in Limen. → `.claude/rules/wildfire.md` |
| A hit rate without a base rate is unreadable | `backtest-wildfire` reports hit rate, base rate and their ratio, over the **fire season only**, never the spin-up days. → `.claude/rules/wildfire.md` |
| MCP admin tools are token-gated | The mutating `limen-ops` MCP tools (`tool_run_monitor`, `tool_build_report`, `tool_forecast_history`, `tool_cycle_start`, `tool_satellite_images_start`, `tool_satellite_start`, `tool_text_save`, `tool_export`, `tool_event_record`, `tool_bulletin_archive`) require `MCP_ADMIN_TOKEN`. Env var **unset** = those tools disabled (fail-closed). |
| Region texts come from outside, checked by code | Without a model key the texts of `spiegazioni_regione` are written by Claude (skill `limen-refresh`, `limen region-text`, MCP `tool_text_*`). `agents/testi_regione.py` saves one only if every number is in the data it was given, the class has not changed, the English matches, and it has no address, alarm term or listed reassuring phrase (a closed list: it does not judge meaning). Otherwise it is not saved. It writes that table only, never a score. A text older than `LLM__BRIEFING_MIN_HOURS`, or about a class the region no longer has, is not shown (`spiegazioni_repo.leggi_attuale`, `regioni_repo`). Publishing is **not** an MCP tool. |
| The lab's write tools have their own token | The `lab_*` write tools of the `limen-lab` MCP server require `LAB__ADMIN_TOKEN`, read through `Settings`, **never** falling back to `MCP_ADMIN_TOKEN`. Unset ⇒ disabled (fail-closed). Every action, refusals included, is a `lab_actions` row; the pause (`lab_control`) stops new queue runs and the planner, not the public-service texts. → `.claude/rules/lab.md` |
| `limen-ops` also serves the open data | With `MCP__DATI_APERTI=true` (default) the server adds limen-agents' 14 read-only open-data tools (`rain_at`, `flood_water`, `ground_motion_before`, `evidence`, `check_numbers`, …) next to the 38 `tool_*`, and its instructions append limen-agents' source rules (`default_instructions()`) after `SERVER_INSTRUCTIONS`. No name is shared; `false` leaves the 38 `tool_*` only. |
| The analyst chooses its readings only where it can | `EVIDENZE__STRUMENTI=true` (default off) lets `RiskAnalystNode` run limen-agents' tool loop (read-only tools, bounded by `EVIDENZE__STRUMENTI_MAX_GIRI` / `_MAX_CHIAMATE` / `_TIMEOUT_S` / `_BUDGET_S` / `_DISTANZA_KM`) on Anthropic, OpenAI and Foundry. Any other provider (llama.cpp, Ollama, stub), or a loop that fails, falls back to the phase-1 plan (`EVIDENZE__ENABLED`), read only then. `notes["analista"]` says which path ran and why. Off ⇒ the node is exactly as before. |
| The install token is not a login | `INSTALLAZIONE__TOKEN` gates the `POST /api/installazione/*` actions through `TokenInstallazioneDep` (header `X-Limen-Token`); reading the state stays public. One shared secret, unset ⇒ disabled (fail-closed). **No users, no sessions**: do not grow it into accounts or an operator area. → `.claude/rules/frontend.md` |
| The faithfulness reviewer is a Message Batch | `fedelta` is the one LLM call that bypasses the gateway: the Claude Message Batches API through the `anthropic` SDK, with `LLM__MODELS__FEDELTA` a Claude id **other than** the briefing author. A missing verdict is `null`, never «fedele». It stays Claude-only with OpenAI selected: no Anthropic key ⇒ skipped. No slow local model is wired in anymore. → `.claude/rules/llm.md` |
| One monthly cap per cloud provider, checked on every call | `LLM__ANTHROPIC_BUDGET_MENSILE_USD` covers **all** Claude spend, `LLM__OPENAI_BUDGET_MENSILE_USD` all OpenAI spend; a model goes on the cap of the price list it is in. Every LLM call writes a `spesa_llm` row; `agents/llm_factory/budget.py` checks the month before any paid call and raises `BudgetSuperatoError` (callers fall back to deterministic text). Unreadable spend ⇒ the call does not run; an OpenAI id missing from `LLM__OPENAI_PREZZI_USD_MTOK` does not run either. Tokens are public, dollars never. → `.claude/rules/llm.md` |
| One inference endpoint | Cloud APIs are called directly (on this host, the only path). Local traffic, when a local engine runs, goes to the LiteLLM gateway (`:8091`), never to llama-swap (`:8083`) directly. From a container the host is `host.docker.internal`, never `127.0.0.1`. → `.claude/rules/llm.md` |
| Un'istanza Open-Meteo propria, anche per GloFAS e onde | Previsione, archivio, portata e onde passano da `OPENMETEO__FORECAST_URL` / `__ARCHIVE_URL` / `__FLOOD_URL` / `__MARINE_URL` (vuote ⇒ API pubblica, tetto 10.000 chiamate/giorno); il profilo compose `meteo` serve l'istanza propria, GloFAS e onde dal bucket (#858). Gli scalari sul centroide stanno in cache per il giorno; con `COPERNICUS__EWDS_KEY` la previsione di portata per nodo viene dall'EWDS (`glofas_previsione`). Un degrado non si scrive mai in cache. `scripts/openmeteo_sync.sh --check` dice cosa risponde davvero. → `.claude/rules/integrations.md` |
| Copernicus attribution stays | Every surface showing flood scores carries «Contains modified Copernicus Emergency Management Service information [Year]» (`frontend/src/lib/attribuzioni.ts`, `report/regioni_pdf.py`) and never presents it as a flood warning. Removing it breaks the licence. EWDS credentials live in `.env`, never in the repo. → `.claude/rules/frontend.md` |
| Published ports bind to loopback | Docker writes its own iptables chains ahead of ufw, so the host's `default deny incoming` does not protect a published port. Every `ports:` entry uses a `LIMEN_*_BIND` variable defaulting to `127.0.0.1`; public exposure goes through a reverse proxy on 443. |

---

## Code rules

- **Edit existing files** rather than creating new ones unless a new module is
  genuinely needed.
- **No documentation files** (`*.md`) without an explicit user request; the
  specs and plans required by «Specs» are the exception.
- **No comments** unless the *why* is non-obvious (hidden constraint, subtle
  invariant, workaround). Don't narrate what the code does.
- **No future-proofing**: don't add validation/fallbacks for cases that can't
  happen, don't introduce abstractions for hypothetical second uses.
- **Optional dependencies**: anything in the `storage` dependency group must
  be guarded by a local import inside the function/`__init__`, so the module
  can be imported without the dep installed.
- **Trust internal code**: validate only at boundaries (user input, external
  APIs).
- **Idempotency**: every CLI command (`limen migrate`, `limen seed`, future
  ingest jobs) must be safely re-runnable.
- **Geometries on the wire** are Shapely objects, not WKT strings. The
  PostGIS codec is registered globally.

### Never

- Edit an applied SQL migration file.
- Import a cloud SDK (`boto3`, `azure.*`, `google.*`) outside
  `data/object_store/`.
- Add `from supabase import …` or any BaaS SDK.
- Use `print`, `logging.basicConfig` outside `core/logging.py`, or build a
  bespoke logger.
- Skip `mypy --strict` errors with `# type: ignore` unless paired with a
  one-line *why* and an issue reference.
- Skip pre-commit hooks (`--no-verify`).

---

## Specs

- **Needed** for a new feature or a change crossing several areas (e.g. engine + API + SPA).
  **Not needed** for bug fixes, dependency updates, text, or measurements that change no behaviour.
- **Where:** `docs/superpowers/specs/YYYY-MM-DD-<slug>-design.md`, written with `limen-spec`:
  requirements `FR-001`, success criteria `SC-001`. The plan goes in `docs/superpowers/plans/`,
  and each task says `Covers: FR-001`.
- **Order:** spec → user's approval → plan → `limen-converge plan` → code → `limen-converge code`
  and the PR reviewers (`invariant-reviewer`, `bug-reviewer`) → PR.
- If the intent changes, update the spec first. A spec never overrides an invariant.
- New specs, plans, skills, agents and rule files are written in English.

---

## Skills to reach for

When the task matches, invoke these skills (via Skill tool / slash command)
before reaching for raw bash:

| Skill | When |
|-------|------|
| `code-review` | A further review on request. The PR reviewers start by themselves, see below. |
| `simplify` | Quick post-edit cleanup pass (same engine as `code-review --fix`). |
| `run` | When you need to actually run `limen seed` / `limen migrate` / `limen monitor-once` to see output. |
| `claude-api` | Any change to the Anthropic factory in `agents/llm_factory/` or to the LiteLLM model roles. |
| `limen-spec` | Before a new feature or a change crossing several areas: writes the spec with numbered requirements. |
| `limen-bugfix` | Anything broken: red test or CI, error, stuck job, wrong value. Starts by itself: cause, failing test, fix, proof, each by a different agent (small ones: the main session). |
| `limen-converge` | After the plan (`plan`) and before the PR (`code`) of a change that has a spec: what is not covered yet. |
| `limen-refresh` | Daily 10:00 update of the data and the public site (`scripts/refresh.sh`: backup, cycle, export, publish, verify). |
| `limen-wiki` | Update `#/come-funziona` and `#/integrazioni` (sources `docs/guida/*.md`, IT + EN) from docs, YAML and code; proposes/builds anatomy figures. |
| `limen-fact-check` | Check news of landslides/floods/fires against what Limen forecast beforehand and update `#/verifiche`. |
| `anatomy` | Isometric interactive figures (vendored, MIT); `limen-wiki` says where they live in the SPA. |
| `mantine-*` | Custom Mantine components, Combobox, forms in the SPA. |
| `loop` | Poll-style monitoring of long-running ingestion/bootstrap jobs. |
| `update-config` | Permissions / hooks / env vars in `settings.json`. |
| `fewer-permission-prompts` | If we keep seeing the same approval prompt, add it to project `settings.json`. |
| `init` | Don't re-run — this file is the result. |

Not relevant here: every `clerk-*` skill (Limen has no user authentication).

---

## Sub-agents (`.claude/agents/`, versioned)

Project sub-agents follow <https://code.claude.com/docs/en/sub-agents>: one
Markdown file each, YAML frontmatter (`name`, `description`, `model`,
`effort`, `tools`/`disallowedTools`, `omitClaudeMd`, `color`) and the system
prompt in the body. Delegate to them to keep verbose output (test logs, grep
dumps, SQL results) out of the main context; invoke explicitly with
`@agent-<name>`.

### Checks that start by themselves (`.claude/settings.json`, `.claude/hooks/`)

| When | What happens |
|---|---|
| Edit of a migration already on `main` | blocked |
| Edit of a Python file | formatted, ruff findings shown at once |
| Commit of a fix that changes code with no test | a question: add the test, or say why none is possible |
| `gh pr create` | blocked until the full gate has run on that exact content and the reviewers of its tier have read it; a later fix of ≤ 60 lines in files they saw keeps the review, except in `config/` and migrations |

The tier comes from the changed files (`python3 .claude/hooks/receipts.py status`): `light` (texts,
images) asks for the gate only; `normal` adds `invariant-reviewer` and `bug-reviewer`; `top` (config,
scoring, migrations, alerts) asks for the most care: `migration-reviewer` joins for migrations,
`scoring-analyst` for hazard configs, scoring and the alert rule. Start the missing agents
without asking the user, reviewers in parallel and with the branch checked out here. Check every finding on the code, unchanged files
included, before fixing or reporting it. `LIMEN_PR_SKIP="<reason>"` only when the user says so.

### Tech lead and implementers

The main session (Opus 5.6) is the **tech lead**: it writes plans and
contracts, assigns tasks, reads every diff, integrates, commits, opens the PR
and talks to the user. Small, isolated tasks go to implementers on smaller
models, in parallel.

1. **Contract first.** File names, signatures, formats and tests are fixed in
   the plan before any implementer starts: an agent missing a decision stops
   and reports, it does not choose.
2. **One file, one agent.** Tasks running together touch disjoint files, each
   in its own worktree (`isolation: "worktree"`), **three at most**. Agents
   that depend on each other run in successive waves, never together. A new
   worktree starts from `main`: the lead commits the contract and each wave on
   the phase branch, and the brief names that branch, which the agent merges first.
3. **Heavy tests one at a time.** Implementers run only their task's tests; the
   full gate (`make check`, SPA included) goes to a single `gate-runner`, on the
   integrated tree. `SALTATO` is not green.
4. **Short hand-off**: files touched, commands with their real outcome,
   deviations, doubts. The lead checks the diff, not the summary.
5. **Two failed attempts** on the same problem ⇒ the task returns to the lead.
6. **Never delegated**: anything in `src/limen/config/` and any threshold, a change to
   an invariant, security and secrets, anything that needs the user's yes.
   A task of a handful of tool calls is done by the lead: a brief costs more.

**The model follows the kind of work, not the importance of the task:**

| Sub-agent | Model | Why that model | Tools | Use it when |
|-----------|-------|----------------|-------|-------------|
| `code-searcher` | `haiku`, effort low | Mechanical: grep and list `file:riga`, no judgement | Read, Grep, Glob — no CLAUDE.md | Before renaming or changing a signature; any "where is X used" |
| `gate-runner` | `haiku`, effort low | Runs commands and compresses output; never decides a fix | Bash, Read, Grep, Glob — no CLAUDE.md | After every change, before a commit (ruff, mypy, pytest unit, SPA) |
| `mechanic` | `haiku`, effort low | Applies text already decided, no judgement | Read, Grep, Glob, Edit, Write, Bash — no CLAUDE.md | Renames over a given list, IT/EN strings given verbatim, links, fixtures |
| `bug-investigator` | `opus`, effort high | Causal reasoning across files; a wrong cause wastes every later step | read-only + single tests | First step of `limen-bugfix` |
| `test-writer` | `sonnet`, effort medium | A test against a known cause and a given expected value | Read, Grep, Glob, Bash, Edit, Write — tests only | After the cause, before the fix; never the fixer |
| `py-implementer` | `sonnet`, effort medium | Writes code against a fixed contract and a given test | Read, Grep, Glob, Bash, Edit, Write | One Python/SQL task of an approved plan |
| `spa-implementer` | `sonnet`, effort medium | Same, for the SPA | Read, Grep, Glob, Bash, Edit, Write | One `frontend/` task of an approved plan |
| `bug-reviewer` | `sonnet`, effort high | Run-time bugs, on a different model from `invariant-reviewer`: different blind spots | read-only + git | Before every PR that changes code, in parallel with `invariant-reviewer` |
| `migration-reviewer` | `sonnet`, effort high | Checklist review with SQL reasoning, narrow scope | read-only + git | Every new `NNN_*.sql` |
| `db-inspector` | `sonnet`, effort medium | Writes correct SQL against a known schema; read-only transaction | Bash (psql via `docker exec`), read-only | When a number from the DB beats a guess. **Operational DB: needs user approval** |
| `source-prober` | `sonnet`, effort medium | Reads the client, reproduces the call, compares formats | Bash (curl), WebFetch, read-only | An integration returns empty/zero — before blaming credentials or quota |
| `spec-reviewer` | `sonnet`, effort high | Checklist review, one requirement at a time, with evidence | read-only + git | Before the PR of a change that has a spec, through `limen-converge` |
| `invariant-reviewer` | `opus`, effort high | Cross-file judgement against the whole invariants table and `.claude/rules/`; a miss here ships a reassuring zero | read-only + git | Before every non-trivial commit/PR |
| `scoring-analyst` | `opus`, effort high | Causal reasoning across YAML → bundle → engine → breakdown, and the cost of moving the V1 champion | read-only | A score looks wrong, an event was missed, or before touching `config/hazards/*.yaml` |

Rules for adding or changing one:

- `haiku` only for work with no judgement (search, run, summarise output,
  apply given text); `sonnet` for bounded analysis with a checklist or code
  against a fixed contract; `opus` only where a wrong
  verdict costs a release (invariants, scoring). Never `opus` for search or runs.
- Mechanical agents set `omitClaudeMd: true`: a grep does not need this
  file. Reviewers and analysts keep it — it is their metro.
- Reviewers and analysts are read-only (`disallowedTools: Edit, Write,
  NotebookEdit`): they report, the main conversation fixes.
- Descriptions are short and say *when* («Usalo in modo proattivo …»); the
  detail goes in the body. Lessons already paid for (quotas, MapServer quirks,
  `node:22` not alpine) belong in the body of the agent that needs them.
- `.gitignore` keeps `.claude/*` local except `skills/`, `agents/` and
  `rules/`.

---

## Common commands

```bash
# The Makefile has only build / up / down / deploy + the gates; the rest is
# docs/manual.md «Operations». `scripts/stack.sh compose …` = docker compose on the stack.
make build                  # images: from GHCR with LIMEN_IMAGE_PREFIX, else built here
make up                     # the whole stack (meteo; IRENE unless LIMEN_IRENE=0, as on this host), waits for /ready, runs limen seed
make down                   # stops the stack, volumes stay
make deploy                 # production (../limen-stack) to origin/main with the GHCR images of
                            # the commit, only with CI green; no build on the host; writes
                            # LIMEN_IMAGE_TAG; with new migrations core first (DEPLOY_REF=sha)
uv sync --all-groups        # Python dependencies
docker compose -f infra/docker/docker-compose.dev.yml up -d --build   # dev DB only: Postgres 16 + PostGIS 3.5 + pg_cron + pgvector
uv run limen seed           # apply migrations + load Puglia/Basilicata AOIs + 1 km grid
uv run limen migrate        # apply pending SQL migrations only
uv run limen bootstrap-static   # fill cell_static_factors; skips steps whose source is unchanged
                                # (--force / LIMEN_BOOTSTRAP_FORCE=1 to recompute anyway)
uv run limen calibrate          # precompute s_static + per-AOI norm stats; S vs ISPRA gate
uv run limen backtest           # replay historical window; §2.5 hit rate / FAR / lead time
                                # (env knobs: LIMEN_BACKTEST_AOI / START / END / HIGH_LEVEL,
                                #  PRECISIONE=P1 / SORGENTI=IR,NR|stampa for the truth set)
uv run limen fwi-backfill       # rebuild the recursive FWI chain from the ERA5 archive
                                # (env knobs: LIMEN_FWI_AOI / LIMEN_FWI_DAYS)
uv run limen backtest-wildfire  # replay the FWI chain against EFFIS burnt-area perimeters
                                # (env: LIMEN_BACKTEST_WILDFIRE_AOI / _START / _END / _LEVEL)
uv run --group copernicus limen fwi-compare  # our FWI chain vs the official Copernicus one
                                # (EWDS cems-fire-historical + EFFIS WMS mf010.*; measure only;
                                #  env: LIMEN_FWI_COMPARE_START / _END / _SOURCE)
uv run limen data-status        # which per-cell static layers are loaded, and what gates the rest
uv run limen dem-tiles [--aoi it-puglia]   # relief tiles (terrain-RGB PMTiles) from LIMEN_DEM_RASTER (#318)
uv run limen record-verification F # fact-check event → verifiche_eventi (+ landslide_events if a landslide)
uv run limen verifications-report   # verified events vs forecasts per hazard, with the base rate
uv run limen dpc-bulletins --archive  # every past DPC bulletin, one row per issue (dpc_bollettini, 139): what was
                                # known the day before an event; plain `dpc-bulletins` = the latest one (#1058)
uv run limen forecast-vs-bulletin  # the same events vs Limen and the DPC bulletin of the day before (#1054)
uv run limen disagreements      # one cause for each Limen error, by a fixed simple rule; read-only (#1055)
uv run limen checks             # the forecast checks (config/forecast_checks.yaml): data awaited, state (#1048);
                                # mature ones are queued by the lab, `quality-check` and `forecast-acceptance` included;
                                # `fact-check-done` and `event-review` leave the two traces they read
uv run limen collect-events    # news → Claude extractor → two outlets → verifiche_eventi (#347; daily job too)
uv run limen measure --hazard wildfire --feature slope_deg --estimate 2021-2023 --verify 2024-2026
                                # read-only stratified AUC + observed/expected of a per-cell feature (#480)
uv run limen measure-crop-burning      # crop_burning_share recomputed up to the estimation end vs EFFIS after (#714)
uv run limen susceptibility-validate  # IFFI-free susceptibility (limen-core FR) vs production S on one AOI:
                                # spatial-block AUC + ROC, Spearman, class agreement; measure only
                                # (env: LIMEN_SUSCEPTIBILITY_AOI / _TRUTH=iffi|events / _BLOCK_M / _FOLDS;
                                #  _SAVE=1 stores the model for the cell card's experimental preview) (#815)
uv run limen import-events F --authority N --license L  # an authority's dated events (CSV/GeoJSON) → verifiche_eventi (#509)
uv run limen truth-catalog    # the truth catalogue: sources merged, duplicates, episodes, frozen periods (#825)
uv run limen gfm-coverage       # Copernicus GFM on the EMS cases from a frozen snapshot: observable share,
                                # delays, same-scene labels (LIMEN_GFM_SAMPLE_DIR recounts the pixels) (#1071)
uv run limen benchmark          # champion vs challengers on comune-day series (LIMEN_BACKTEST_SERIE):
                                # threshold from calibration days only, measured on test days,
                                # episode-cluster bootstrap (env: LIMEN_BENCHMARK_SERIE / _PERICOLO) (#826)
uv run limen archive-report R.md  # a measurement report + its provenance (commit, model_version, env) → docs/misure (#481)
uv run limen lab add "nome" --aoi it-liguria -p LIMEN_BACKTEST_START=… -p LIMEN_BACKTEST_END=…
                                # queue a measurement for the limen-lab container (#834): backtest,
                                # backtest-flood/-wildfire, verifications-report, shadow-report, measure(-crop-burning),
                                # truth-catalog, benchmark
                                # (`--command`, rules in core/lab.py); the container queues by itself the
                                # runs of config/lab_programma.yaml (one entry per measurement issue,
                                # or why it is blocked); `lab program`, `lab list`, `lab cancel ID`,
                                # `lab retry ID` (a failed run again), `--after NOME` (prerequisite);
                                # interrupted runs requeue themselves ≤2×, next run chosen by
                                # config/lab_scheduler.yaml (#876),
                                # `lab decide ID GO|NO-GO --note …` (the AI decider takes it,
                                # a human can override); `lab decisions` (the AI's decisions,
                                # rationale and outcome); #/laboratorio
                                # `add` refuses a run whose fingerprint (measure + commit + YAML +
                                # data snapshot) is already in the registry unless `--force`;
                                # `lab history ISSUE|FINGERPRINT` = past runs, metrics, decisions as JSON (#871)
                                # `lab plan --hazard H [--baseline|--compare]` (AI planner, #870,
                                # from the worker), `lab proposals list|accept ID|reject ID`
                                # `lab campaign start --hazard H [--strategy halving|random] --note …`,
                                # `lab campaign list|show ID|cancel ID` (multi-fidelity, #876)
uv run limen case-report        # the August 2021 Isarco flood from a frozen snapshot in the package: coverage, peaks,
                                # figure; no network, no DB (#1075)
uv run limen lead-time 077014 wildfire 2026-10-10T15:00+02:00   # how early Limen saw an event (JSON)

scripts/init_data.sh        # a new machine's data: migrate, seed, events, static layers, calibrate
scripts/load_static_data.sh # load every configured layer, then report
scripts/load_static_data.sh flood   # same, with the note on the layer flood actually needs
uv run limen cycle              # scores and forecast up to date, then exit (0 = ready to publish);
                                # waits for the worker, computes only the forecast it missed
                                # (--stato = JSON only, --attesa-minuti N, --worker-spento = compute all here)
scripts/refresh.sh              # the daily update: backup, cycle, export-demo, publish, verify online
                                # (--prova = snapshot checked, not published; --pubblica = publish the last checked one)
uv run limen region-text list   # regions whose text Claude has to write; `context` gives numbers and rules,
                                # `save` refuses a number that is not in the data (same as MCP `tool_text_*`)
uv run limen monitor-once       # run the MAF workflow once for an AOI
                                # (env knobs: LIMEN_MONITOR_AOI / CELL_LIMIT)
uv run limen serve              # start the FastAPI server on API__HOST:API__PORT (default :8080)
                                # /docs , /redoc , /health , /ready , /api/...

# Frontend (separate npm workspace under ./frontend)
( cd frontend && npm install )    # one-shot bootstrap
( cd frontend && npm run dev )    # Vite dev server on :5173
( cd frontend && npm test )       # Vitest + Testing Library
( cd frontend && npm run lint )   # ESLint
( cd frontend && npm run build )  # static dist/ for nginx / FastAPI mount
make test                   # unit + integration (testcontainers)
uv run pytest tests/unit    # fast, no Docker
uv run pytest -m slow       # slow tests (deselected by default)
make lint                   # ruff check + format check
make format                 # ruff format
make typecheck              # mypy --strict on src/
make check                  # scripts/gate.sh full: what CI checks, in parallel (book and images stay in CI)
scripts/gate.sh             # the quick gate: no integration tests
scripts/red_green.sh T      # the proof of a fix: test T is red on the old code, green now (LIMEN_REPEAT=n)
```

**On the x86 server (`/srv/appdata/git/limen`)** there is no Node — the SPA
gates run in `node:22` (not alpine) with `--user`; on the development Mac they
run with the local Node. `gate-runner` picks the right one. Integration tests use the official `postgis/postgis`
image; on Apple Silicon override with `LIMEN_TEST_POSTGIS_IMAGE`
(`imresamu/postgis-arm64:16-3.5`). If `docker run hello-world` times out,
a red integration run is the disk, not the code.

---

## Repository map

Only what `ls` does not say:

```
src/limen/
├── cli/                 # `limen` entry point, ~40 subcommands
├── config/hazards/      # landslide|flood|wildfire|cascades.yaml — every scoring number
├── agents/
│   ├── llm_factory/     # ChatClient Protocol + providers + resolver + budget
│   ├── workflow_runtime/# MAF-shaped shim: Executor, @handler, WorkflowBuilder
│   ├── executors/       # one workflow step each (fetch, scoring, persist, alert, shadow)
│   ├── chat_agents/     # RiskAnalyst, Briefing, Fedelta, Traduttore: adapters over limen_agents.chat
│   └── workflows/       # main_workflow, forecast, forecast_history, escalation_workflow
├── api/
│   ├── endpoints/       # routes only, no business logic
│   └── jobs/            # APScheduler jobs, run by `limen worker`
├── core/
│   ├── cascades/        # multi-hazard attention index + cascade rules
│   ├── features/        # CellFeatureBundle assembler (single V1+V2 path)
│   └── scoring/         # landslide V1 engine at the top level; flood/, wildfire/;
│                        # ml_engine.py (shadow); registry.py + resolver.py
├── integrations/        # _http.py (shared client + tenacity) + one package per source;
│                        # static_bootstrap/
├── ml/                  # feature store, train (promotion gate), shadow, monitoring/ (drift)
└── data/                # db.py (pool + PostGIS codec), migrate.py, migrations/ (immutable),
                         # object_store/, caching/, repos/ (one per table family), seed/

frontend/                # Vite + TypeScript + React + Mantine + MapLibre SPA (own npm workspace)
infra/docker/            # compose files: dev, demo, geoserver, inference, meteo, observability
scripts/load_static_data.sh   # the one path for static data
.claude/{skills,agents,rules}/  # versioned
```

---

## Phase boundary (what's out of scope NOW)

Do not start implementing — these land in later prompts and have explicit
extension points already:

- **Fase 1 hazard-agnostic (#57) is DONE**: `hazard_type` is a first-class
  dimension, engines resolve from a 2-D registry, config is per hazard, and
  API/MCP/A2A take an optional `hazard`.
- **Fase 3a flood (#63) is DONE and the hazard is ENABLED**: `flood.yaml`,
  the two pure triggers, the engine, the basin-scale fluvial probe, the CLMS
  imperviousness ingest and the SPA's cold palette. All three enum hazards
  now have a schema, an engine and a workflow — `check_scorable` passes for
  every one. Two caveats: without the ISPRA hydraulic mosaic loaded (`scripts/load_static_data.sh`
  downloads it and `limen load-vectors` loads it into Limen's own database,
  schema `sorgenti`, #426 — GeoServer is optional) every cell falls back to
  `susceptibility.unmapped` and the flood map is uniform; and **EFAS return
  periods are deliberately not implemented** — they need a CDS account plus a
  NetCDF dependency, so the client could not be exercised. GloFAS through
  Open-Meteo is the fluvial signal, and it needs no credentials.
- **Fase 2a-2b wildfire (#61, #62) is DONE and the hazard is ENABLED**: the
  FWI chain, `wildfire.yaml`, the engine, the `FwiUpdate` workflow step,
  `limen fwi-backfill`, `limen backtest-wildfire`, the WUI static factor and
  the SPA's per-hazard palette. `landuse_code` (CORINE 2018) and `slope_deg`
  (DTM) are downloaded by the init (`scripts/load_static_data.sh`, step 3/7)
  and filled for the whole country (312,547 and 311,879 cells out of 312,550
  on 2026-11-20): the terrain term does modulate the FWI, and the `fuel`
  table in `wildfire.yaml` is calibrated per CORINE class on the 2024-2026
  backtests. Only a deployment that skips the geodata download falls back to
  the FWI map. The EFFIS perimeter service
  **needs no credentials** — the earlier conclusion that it required CEMS
  accreditation was wrong, and the fix was in our own client. Measured on
  Basilicata against real perimeters: hit rate 79 % against a 43 % base rate
  in 2025, 100 % against 28 % in 2024.
- **V2 ML engine and KG grounding exist** (`core/scoring/ml_engine.py`,
  `agents/grounding/`) but stay subordinate: ML runs as the nightly shadow
  challenger, the KG only adds citations. Promotion is operator-driven.
- **Authentication is gone** (epic #69, children #70-#73): no `limen.auth`,
  no `/api/auth/*` or `/api/admin/*`, no SPID seam, no `users`/`sessions`/
  `auth_codes` tables (dropped by migration 045). An operator web area is
  explicitly parked, not planned — see memory `auth-decision`.
- DEM, CORINE and the geological map have ingest pipelines
  (`integrations/{dem,corine,geological}`) and the init downloads their
  sources (`limen geodata-sync`). Where a source is missing the
  `cell_static_factors` columns stay NULL and the bootstrap logs
  `static_bootstrap.skip`. `limen data-status` says which are loaded.

If asked to "make it work end-to-end", clarify which phase the user wants
to advance.

---

## Where to look

- **README.md** — short public page: text, screenshots, button to the public map.
- **docs/manual.md** (IT: `docs/manuale.md`) — full manual: architecture diagram, schema
  highlights, configuration reference.
- **`.env.example`** — the few env vars to get started; every other one is in
  one template per context, `env/*.env.example`. `.env` and `env/*.env` are read
  together (`scripts/env.sh`, `ENV_FILES` in `settings.py`), `.env` wins.
- **`docs/`** — `architecture.md`, `scoring-model.md`, `warning-logic.md`,
  `data-model.md`, `inference.md`, `runbook.md`, `deployment.md`, `ml.md`,
  `grounding.md`; `docs/guida/` feeds the SPA wiki.
- **Memories** at `~/.claude/projects/<slug of the repo path>/memory/`
  (local to each machine; `docs/HANDOFF.md` carries what must survive a move).
- **Project doc**: `Limen_Project_Document.md` (when present at repo root)
  is the authoritative architectural reference for phases beyond the
  current scaffold.
