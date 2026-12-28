# Commands, repository map and phases

Moved out of `CLAUDE.md` on 2026-12-28, word for word: that file loads in every session, this one when
needed. The operations manual is [manual.md](manual.md).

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

## Repository map

Only what `ls` does not say:

```
src/limen/
├── cli/                 # `limen` entry point, 100+ subcommands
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

## Phase boundary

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
