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
without asking the user, reviewers in parallel and with the branch checked out here. Check every
finding on the code, unchanged files included, before fixing or reporting it. `LIMEN_PR_SKIP="<reason>"` only when the user says so.
Merge only after `gh pr checks <n> --required --watch` is green, never with `gh pr merge --auto`: it
merged #1136 while the CI was still running.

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

**The model follows the kind of work, not the importance of the task**: `haiku` for search, runs and
text already decided; `sonnet` for a bounded checklist or code against a fixed contract; `opus` only
where a wrong verdict costs a release. Each agent's description says when to use it; the table with the
reasons and the rules for adding one are in `.claude/rules/agents.md`: read it before changing an agent.

---

## Common commands

The main commands, annotated with their env knobs, are in [`docs/commands.md`](./docs/commands.md), with
the quirks of the x86 server (no Node there); the complete list is `uv run limen --help`.

```bash
uv sync --all-groups        # Python dependencies
scripts/gate.sh             # the quick gate, before a commit: no integration tests
make check                  # the full gate, before a PR (scripts/gate.sh full)
scripts/red_green.sh T      # the proof of a fix: test T is red on the old code, green now
uv run pytest tests/unit    # fast, no Docker
make up / make down         # the whole stack; make deploy = production, only with CI green
uv run limen --help         # 100+ subcommands: migrate, seed, cycle, monitor-once, backtest, lab …
scripts/load_static_data.sh # the one path for static data
scripts/refresh.sh          # the daily update of data and public site
( cd frontend && npm run dev )
```

Many commands write, and `restore` overwrites the database. Unless a command's description says
read-only or measure only, assume it writes, and check which database `.env` points at first.

---

## Repository map

`src/limen/`: `config/hazards/` every scoring number; `core/` domain logic (the engines in `core/scoring/` are pure); `agents/` workflows,
executors, LLM; `integrations/` one package per source; `data/` database, migrations (immutable), repos;
`api/` routes and jobs; `ml/`; `cli/`. `frontend/` is its own npm workspace. The annotated tree is in
[`docs/commands.md`](./docs/commands.md#repository-map).

---

## Phase boundary

All three hazards are enabled, and authentication is gone (epic #69) and not to be rebuilt. EFAS return
periods are deliberately not implemented. The ML engine and the KG stay subordinate: shadow and
citations. State and caveats of each phase: [`docs/commands.md`](./docs/commands.md#phase-boundary).
If asked to "make it work end-to-end", clarify which phase the user wants to advance.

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
