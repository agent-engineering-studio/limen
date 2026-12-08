# limen-core / limen-lab / limen — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Riorganizzare Limen in tre ruoli: `limen-core` (raccolta, motori deterministici, ML, allerte per comune, database), `limen-lab` (tutta l'AI, le misure, le decisioni e l'applicazione dei parametri), `limen` (SPA + API in sola lettura).

**Architecture:** Un solo repository e una sola immagine. I ruoli sono servizi del compose e confini sugli import, provati in CI. L'allerta pubblica diventa per comune, calcolata in `limen-core` con la regola e la soglia che il lab ottimizza e attiva dentro le guardie della #880.

**Tech Stack:** Python 3.12, uv, asyncpg + PostGIS, APScheduler, FastAPI, MCP (limen-agents `create_server`), Vite/React, docker compose.

**Spec:** `docs/superpowers/specs/2026-12-08-limen-core-lab-design.md`

## Global Constraints

- Nomi nuovi (variabili, env, container, comandi, opzioni, tabelle, colonne) in inglese; testi, commenti e docstring in italiano.
- Mai modificare una migrazione applicata: l'ultima applicata è `121_cell_flow_graph.sql`; le nuove partono da `122`.
- `limen-core` e l'API pubblica non importano `limen.agents.chat_agents`, `limen.agents.llm_factory`, `limen.agents.grounding` (eccezione: `deterministic_briefing`).
- Il sottoprocesso di ogni misura del lab gira senza chiavi LLM (`ambiente()` di `limen.cli.lab` le toglie già: non cambiare).
- Ogni chiamata LLM passa dal gateway LiteLLM (`:8091`, da container `host.docker.internal`), scrive `spesa_llm` e rispetta `LLM__ANTHROPIC_BUDGET_MENSILE_USD`; eccezione: il revisore batch della fedeltà.
- L'AI non scrive mai punteggi, classi o allerte. I numeri cambiano solo tramite una versione di parametri passata da `parameter_promotion.decide`.
- «Non misurato» non è «nessun pericolo»: un comune senza celle misurate ha stato d'allerta `None`, mai `False`.
- Gate: `ruff check`, `ruff format --check`, `mypy --strict src/`, `pytest tests/unit` (3 fallimenti noti in `test_radice_dati`); i test d'integrazione uno alla volta, seminando solo `SEED_SMALL_AOI`.
- Porte pubblicate solo su loopback con una variabile `LIMEN_*_BIND`.
- Commit con le righe `Co-Authored-By` / `Claude-Session` della sessione; mai `git add -A`.

## Review Focus

1. **Un comune metà misurato:** se alcune celle del comune sono misurate e altre no, il valore orario del comune è il massimo delle sole misurate. Se nessuna è misurata, il valore è `None`, e il giorno è `None` solo se tutte le ore sono `None`. Test in Task 2.
2. **Lab giù o versione illeggibile:** l'allerta oraria usa la versione di base dello YAML e logga `lab_params.fallback`; lo sweep non solleva. Test in Task 3.
3. **Cambio di versione a metà giornata:** ogni riga di `comune_alerts` porta la versione con cui è stata calcolata, e la misura di conferma confronta solo righe della stessa versione. Test in Task 3 e Task 8.
4. **Il lab in pausa:** con la coda in pausa nessuna corsa parte, ma una corsa già in esecuzione finisce. Le misure periodiche si accumulano una sola volta per giorno, per nome. Test in Task 9.
5. **Token MCP assente o sbagliato:** gli strumenti di scrittura del lab rifiutano senza fare nulla e senza rivelare se il token esiste. Test in Task 9.

---

### Task 1: `worker` diventa `core`, compose diviso, migrazioni a `limen-core`

**Files:**
- Create: `infra/docker/docker-compose.backend.yml`, `infra/docker/docker-compose.frontend.yml`
- Modify: `infra/docker/docker-compose.demo.yml` (diventa `include:` dei due file più `options`/volumi condivisi), `src/limen/cli/worker.py`, `src/limen/api/main.py:52-60`, `Makefile`, `scripts/nuovo_host.sh`, `docs/runbook.md`, `docs/deployment.md`, `docs/HANDOFF.md`
- Test: `tests/unit/test_compose_services.py`, `tests/unit/test_worker_boot.py`

**Interfaces:**
- Produces: servizio compose `core`, `container_name: limen-core`, comando invariato `["limen", "worker"]`; `api`, `lab`, `lab-api`, `mcp` hanno `depends_on: core: condition: service_healthy`.
- Produces: `async def prepare_database(settings: Settings) -> None` in `src/limen/cli/worker.py` = `run_migrations()` + `imposta_password_dei_ruoli(settings)` + `crea_database_mlflow(settings)`, chiamata all'avvio del worker prima di `register_jobs`.

- [ ] **Step 1:** Scrivi `test_compose_services.py`. Carica con `yaml.safe_load` i due file e controlla:
  - backend = {`postgres`, `core`, `lab`, `lab-api`, `lab-updater`, `mcp`, `mosquitto`};
  - frontend = {`api`, `pg_tileserv`, `frontend`, `frontend-static`, `proxy`, `caddyfile`};
  - `core.container_name == "limen-core"`;
  - nessun `depends_on` punta a `api`;
  - `api.environment.SCHEDULER__ENABLED == "false"`.
- [ ] **Step 2:** Scrivi `test_worker_boot.py::test_worker_prepares_database_before_jobs`. Con monkeypatch su `run_migrations`, `imposta_password_dei_ruoli`, `crea_database_mlflow` e `register_jobs`, l'ordine delle chiamate è `["migrate", "passwords", "mlflow", "jobs"]`.
- [ ] **Step 3:** Esegui `uv run pytest tests/unit/test_compose_services.py tests/unit/test_worker_boot.py -v`. Atteso: FAIL.
- [ ] **Step 4:** Dividi il compose e sposta la preparazione del DB nel worker. L'API attende lo schema con `_wait_for_schema` invece di migrare. Aggiorna `test_compose_porte.py` se legge il file demo.
- [ ] **Step 5:** Aggiorna `Makefile` (`up-stack`), `nuovo_host.sh` e i tre documenti: `limen-worker` → `limen-core`, migrazioni applicate da `limen-core`.
- [ ] **Step 6:** Esegui i gate. Atteso: verdi. Esegui anche `docker compose -f infra/docker/docker-compose.demo.yml config -q`. Atteso: nessun errore.
- [ ] **Step 7:** Commit `feat(stack): il worker diventa limen-core, compose backend/frontend (#884)`.

### Task 2: La regola d'allerta per comune, pura

**Files:**
- Create: `src/limen/core/comune_alerts.py`
- Modify: `src/limen/config/hazards/{landslide,flood,wildfire}.yaml` (blocco `alert_rule`), gli schemi in `src/limen/config/hazards/` (`SCHEMA_BY_HAZARD`), `src/limen/config/parameter_promotion.yaml` + `src/limen/core/parameter_promotion.py:49-53` (`AlertRuleLimits.cutoff: _FloatRange`)
- Test: `tests/unit/test_comune_alerts.py`, `tests/unit/test_parameter_promotion.py`

**Interfaces:**
- Consumes: `apply_rule(series, rule)` e `normalize(rule)` da `limen.core.alert_rule_search`; `Serie` da `limen.core.benchmark`.
- Produces:
  - `AlertRuleParams` (pydantic, frozen): `aggregation: Literal["day","max","mean","ewma"]`, `window_days: int`, `decay: float`, `cutoff: float`;
  - `def comune_day_values(hourly: Mapping[str, Mapping[datetime, float | None]], tz: ZoneInfo) -> Serie`, cioè il massimo del giorno italiano sulle ore misurate, `None` se nessuna;
  - `def comune_alert_states(series: Serie, params: AlertRuleParams, day: date) -> dict[str, bool | None]`;
  - `def base_rule(hazard: HazardType) -> AlertRuleParams`, letta dallo YAML del pericolo.

- [ ] **Step 1:** Scrivi i test:
  - `test_unmeasured_comune_is_none_not_false`: tutte le ore `None` ⇒ stato `None`;
  - `test_partially_measured_day_uses_measured_hours`;
  - `test_state_matches_apply_rule`: per `max`/`mean`/`ewma` lo stato è `apply_rule(...)[c][day] >= cutoff`;
  - `test_base_rule_from_yaml_override`: un override YAML via fixture cambia `cutoff`;
  - in `test_parameter_promotion.py`, `check_limits` rifiuta un `cutoff` fuori da `[low, high]`.
- [ ] **Step 2:** Esegui i test. Atteso: FAIL.
- [ ] **Step 3:** Implementa le funzioni. Valori di base nello YAML: per ogni pericolo `aggregation: day, window_days: 1, decay: 0.5`, e `cutoff` uguale al limite inferiore della classe che oggi fa partire l'allerta (dalla soglia di `alert_dispatch` per quel pericolo), così il carico iniziale resta vicino a quello di oggi. Limiti di `cutoff` in `parameter_promotion.yaml`: `low: 0.2, high: 0.9`.
- [ ] **Step 4:** Esegui i test. Atteso: PASS. Esegui i gate.
- [ ] **Step 5:** Commit `feat(alerts): regola d'allerta per comune, pura, con base nello YAML (#884)`.

### Task 3: `comune_alerts` calcolata da `limen-core`

**Files:**
- Create: `src/limen/data/migrations/122_comune_alerts.sql`, `src/limen/data/repos/comune_alerts_repo.py`, `src/limen/core/active_rule.py`
- Modify: `src/limen/api/jobs/hourly_monitoring.py`, `src/limen/api/jobs/forecast_history.py` (al termine di ogni corsa), le funzioni `ensure_partitions()` / `drop_expired_partitions()` ridefinite nella 122
- Test: `tests/unit/test_active_rule.py`, `tests/integration/test_comune_alerts_repo.py`

**Interfaces:**
- Consumes: Task 2.
- Produces:
  - Tabella `comune_alerts`:
    - colonne `istat_code text`, `hazard_type text`, `day date`, `horizon_h int` (0 = osservato), `value double precision NULL`, `cutoff double precision`, `alert boolean NULL`, `params_version_id bigint NULL` (riferimento a `lab_parameter_versions`), `computed_at timestamptz`;
    - PK `(istat_code, hazard_type, day, horizon_h)`;
    - RANGE per `day`, retention 400 giorni via `drop_expired_partitions()`;
    - `GRANT SELECT` a `limen_lab` e `limen_tiles`.
  - `async def active_rule(hazard: HazardType) -> tuple[AlertRuleParams, int | None]`: la versione attiva di `lab_parameter_versions` sovrapposta a `base_rule`. Su qualsiasi errore, o senza versione attiva, restituisce `(base_rule(h), None)` e logga `lab_params.fallback`.
  - `async def compute_and_store(hazard: HazardType, day: date, horizon_h: int, now: datetime) -> int`, nel repo: legge le ore del giorno da `risk_assessments` (per `horizon_h=0`) o da `latest_forecast` (per +24/+48/+72), celle con `measured IS NOT FALSE`, poi fa l'upsert.

- [ ] **Step 1:** Scrivi `test_active_rule.py`:
  - `test_fallback_on_db_error` (repo che solleva ⇒ base, `None`, log `lab_params.fallback`);
  - `test_overlay_active_version`;
  - `test_invalid_version_falls_back`.
- [ ] **Step 2:** Scrivi `test_comune_alerts_repo.py` (integrazione, `SEED_SMALL_AOI`). Inserisce punteggi orari su due celle dello stesso comune (una `measured=false`), chiama `compute_and_store`, e controlla:
  - `value` è il massimo della sola cella misurata;
  - un secondo calcolo con una versione attiva diversa riscrive `params_version_id`.
- [ ] **Step 3:** Esegui i test. Atteso: FAIL.
- [ ] **Step 4:** Scrivi la migrazione. La partizione del giorno corrente va creata da `ensure_partitions()`, che la 122 ridefinisce aggiungendo `comune_alerts` alla lista; mantieni `SECURITY DEFINER`/`search_path` come nell'originale. Implementa il repo e `active_rule`, e chiama `compute_and_store` alla fine dello sweep orario (osservato) e di ogni corsa di previsione (+24/+48/+72), dentro `try/except` che logga e non interrompe il job.
- [ ] **Step 5:** Esegui unit e integrazione, una alla volta. Atteso: PASS. Fai rivedere la migrazione a `migration-reviewer`.
- [ ] **Step 6:** Commit `feat(alerts): comune_alerts calcolata dopo sweep e previsioni (migr. 122) (#884)`.

### Task 4: L'allerta pubblica per comune

**Files:**
- Create: `src/limen/data/migrations/123_alert_dispatches_comune.sql` (colonna `istat_code text NULL` + indice `(istat_code, hazard_type, dispatched_at)`)
- Modify:
  - `src/limen/config/settings.py` (`AlertsSettings.level: Literal["cell", "comune"] = "cell"`, env `ALERTS__LEVEL`);
  - `src/limen/agents/executors/alert_dispatch.py`;
  - `src/limen/api/jobs/forecast_monitoring.py`;
  - `src/limen/data/repos/alert_dispatches_repo.py` (`comuni_dispatched_within`);
  - `src/limen/api/endpoints/` (nuovo `comune_alerts.py`, `GET /api/comuni/alerts?hazard=&horizon=`);
  - SPA: `frontend/src/` (livello della mappa dei comuni in allerta e badge nella scheda comune, colori dalla rampa esistente e grigio per `None`).
- Test: `tests/unit/test_alert_dispatch_comune.py`, `frontend/src/__tests__/ComuneAlerts.test.tsx`

**Interfaces:**
- Consumes: `comune_alerts` (Task 3).
- Produces: `async def comuni_dispatched_within(istat_codes: Iterable[str], *, window: timedelta, now: datetime | None = None, hazard: HazardType = DEFAULT_HAZARD) -> set[str]`.

- [ ] **Step 1:** Scrivi i test:
  - `test_comune_level_dispatches_per_comune_once_in_window`;
  - `test_cell_level_unchanged` (con `level="cell"` il percorso di oggi è identico, golden sul payload);
  - `test_none_state_never_dispatched`;
  - `test_summary_it_is_deterministic` (nessuna chiamata LLM);
  - il test SPA: comune `alert: null` ⇒ grigio con etichetta «non misurato».
- [ ] **Step 2:** Esegui i test. Atteso: FAIL.
- [ ] **Step 3:** Implementa. Con `level="comune"` il dispatcher e le allerte di previsione leggono `comune_alerts` invece delle celle. La deduplica passa da `comuni_dispatched_within`, e Telegram riceve il comune direttamente. Il default resta `cell`: il passaggio a `comune` è un passo del rilascio (Task 12), dopo aver confrontato il carico.
- [ ] **Step 4:** Esegui i test e i gate, più i gate della SPA (`gate-runner`, `node:22`). Atteso: verdi.
- [ ] **Step 5:** Commit `feat(alerts): allerta pubblica per comune dietro ALERTS__LEVEL (migr. 123) (#884)`.

### Task 5: Il lab prende l'AI

**Files:**
- Create:
  - `src/limen/data/migrations/124_lab_ai_grants.sql`: GRANT a `limen_lab` di INSERT su `spesa_llm`, INSERT/UPDATE su `spiegazioni_regione`, `verifiche_eventi`, `landslide_events`, `job_runs`, sulle tabelle di `qualita_dati_repo`, sulla nuova `event_corrections` (Task 10);
  - `src/limen/cli/lab_agents.py` (`limen lab agents`);
  - `src/limen/lab_agents/jobs.py`.
- Modify:
  - `src/limen/api/jobs/registration.py`: togli `briefing-enrichment`, `fedelta-racconti`, `raccolta-eventi`;
  - `src/limen/api/jobs/nightly.py`: togli `qualita_dati` da `STEPS`;
  - `infra/docker/docker-compose.backend.yml`:
    - nuovo servizio `lab-agents`, `container_name: limen-lab-agents`, comando `["limen", "lab", "agents"]`, con le variabili LLM del gateway e `LAB__PLANNER_ALLOWED: "true"`;
    - `core` e `api` con chiavi LLM vuote;
    - `lab` e `lab-api` restano senza chiavi;
  - `src/limen/cli/lab_plan.py:193-205`: `refusal()` accetta il ruolo `limen_lab` ora che scrive `spesa_llm`.
- Test: `tests/unit/test_lab_agents_jobs.py`, `tests/unit/test_core_has_no_ai_jobs.py`

**Interfaces:**
- Produces: `async def register_ai_jobs(scheduler: AsyncScheduler, deps: AppDependencies) -> list[str]`. Registra `limen-briefing-enrichment`, `limen-raccolta-eventi`, `limen-fedelta-racconti` e `limen-qualita-dati`, quest'ultimo all'ora notturna. Registra anche `limen-lab-planner`: una sessione di `lab_plan` al giorno, dentro i tetti `max_proposals_per_day`. Gli id dei job restano quelli di oggi.

- [ ] **Step 1:** Scrivi i test:
  - `test_core_registers_no_llm_job`: l'insieme registrato da `register_jobs` non interseca quello di `register_ai_jobs`;
  - `test_lab_agents_registers_ai_jobs`;
  - `test_qualita_dati_not_in_nightly_steps`;
  - `test_planner_allowed_for_lab_role`.
  - `test_unfaithful_narrative_is_redone_once_then_fallback`: un verdetto `non_fedele` di `fedelta-racconti` fa rifare la spiegazione al giro successivo di `briefing-enrichment`. Se il secondo verdetto è ancora `non_fedele`, si salva il briefing deterministico con `ripiego = true`. Un verdetto `null` non blocca nulla.
- [ ] **Step 2:** Esegui i test. Atteso: FAIL.
- [ ] **Step 3:** Implementa. `limen lab agents` = pool DB, `AppDependencies` con `llm_factory`, APScheduler, `register_ai_jobs` e battito. Una replica. La migrazione è solo GRANT.
- [ ] **Step 4:** Esegui i gate e `docker compose ... config -q`. Atteso: verdi.
- [ ] **Step 5:** Commit `feat(lab): l'AI passa al lab, servizio lab-agents (migr. 124) (#884)`.

### Task 6: Misure periodiche nella coda del lab

**Files:**
- Modify:
  - `src/limen/config/lab_programma.yaml` e il suo modello in `src/limen/core/lab.py`: campo `every: Literal["day","week"] | None`;
  - `src/limen/cli/lab.py:454-472` (`accoda_programma`);
  - `_ciclo`: rilegge il programma a ogni cambio di giorno UTC, non solo al primo giro.
- Test: `tests/unit/test_lab_programma_every.py`

**Interfaces:**
- Produces: `def periodic_name(nome: str, every: str, today: date) -> str`. Con `day` restituisce `f"{nome} · {today.isoformat()}"`; con `week` usa la settimana ISO (`f"{nome} · {today.isocalendar().year}-W{today.isocalendar().week:02d}"`).

- [ ] **Step 1:** Scrivi i test:
  - `test_daily_run_enqueued_once_per_day`: due chiamate nello stesso giorno ⇒ una sola corsa;
  - `test_weekly_name_iso_week`;
  - `test_programma_has_periodic_entries`: esistono voci `every` per `verifiche-report`, `shadow-report`, `benchmark` e `prospective-shadow` (Task 7).
- [ ] **Step 2:** Esegui i test. Atteso: FAIL. Implementa. Esegui i test e i gate. Atteso: PASS.
- [ ] **Step 3:** Commit `feat(lab): misure periodiche nella coda (every: day|week) (#884)`.

### Task 7: Misura prospettica in ombra (#876)

**Files:**
- Create: `src/limen/cli/prospective_shadow.py` (comando `prospective-shadow`, aggiunto a `COMANDI` in `src/limen/core/lab.py` e a `lab_spazio.yaml`), `src/limen/data/migrations/125_lab_prospective.sql` (tabella `lab_prospective_evidence`: `version_id`, `hazard_type`, `measured_from`, `measured_to`, `events`, `episodes`, `lead_recall`, `reference_lead_recall`, `load`, `computed_at`)
- Modify: `src/limen/cli/lab_params.py` (`consider_experiment` legge l'ultima evidenza della proposta e la passa a `decide`)
- Test: `tests/unit/test_prospective_shadow.py`

**Interfaces:**
- Consumes: `comune_day_values`, `comune_alert_states` (Task 2); `ProspectiveEvidence`, `decide` (`parameter_promotion`); la verità del catalogo, con i filtri `LIMEN_TRUTH_*` come `benchmark`.
- Produces: `def evidence_for(series: Serie, proposed: AlertRuleParams, reference: AlertRuleParams, events: Sequence[bm.EventoVero], since: datetime) -> ProspectiveEvidence`.
  - La serie è quella di produzione (osservato, `horizon_h=0`) dei giorni successivi alla proposta, dentro il periodo sigillato.
  - Il riferimento è la versione attiva, o la base dello YAML.
  - Recall con anticipo e carico vengono calcolati come in `alert_rule_search.make_evaluator`.

- [ ] **Step 1:** Scrivi i test:
  - `test_evidence_same_days_for_both_rules`;
  - `test_no_events_gives_none_recall_hold` (`decide` ⇒ `hold`);
  - `test_better_rule_activates_with_switch` (`apply_switch=True`, gate GO ⇒ `activate`).
- [ ] **Step 2:** Esegui i test. Atteso: FAIL. Implementa. Il comando legge le serie dal DB in sola lettura e scrive solo `lab_prospective_evidence`. Esegui i test e i gate. Atteso: PASS. Fai rivedere la migrazione a `migration-reviewer`.
- [ ] **Step 3:** Commit `feat(lab): misura prospettica in ombra, decide può attivare (migr. 125) (#876)`.

### Task 8: Conferma dopo l'attivazione e rollback automatico

**Files:**
- Create: `src/limen/cli/active_health.py` (comando `active-health`, in `COMANDI`, voce periodica `every: day` nel programma)
- Modify: `src/limen/cli/lab_params.py` (`rollback(hazard, reason, actor)` riusato)
- Test: `tests/unit/test_active_health.py`

**Interfaces:**
- Consumes: `Health`, `rollback_reasons` (`parameter_promotion`); le righe di `comune_alerts` con `params_version_id` = versione attiva e quelle della versione precedente.
- Produces: `async def check_active(hazard: HazardType) -> list[str]`. Restituisce i motivi; se non è vuota, esegue il rollback con `actor="lab:active-health"` e lo registra.

- [ ] **Step 1:** Scrivi i test:
  - `test_load_over_cap_rolls_back`;
  - `test_recall_drop_over_margin_rolls_back` (margine `rollback.lead_recall_drop` = 0.05);
  - `test_few_episodes_only_load_checked`;
  - `test_rows_of_other_versions_ignored`.
- [ ] **Step 2:** Esegui i test. Atteso: FAIL. Implementa. Esegui i test e i gate. Atteso: PASS.
- [ ] **Step 3:** Commit `feat(lab): conferma della versione attiva e rollback automatico (#884)`.

### Task 9: Supervisione: pausa e strumenti MCP di scrittura

**Files:**
- Create: `src/limen/data/migrations/126_lab_control.sql` (tabella `lab_control`, una riga: `paused boolean`, `changed_at`, `changed_by`; tabella `lab_actions`: `id`, `at`, `actor`, `action`, `target`, `detail jsonb`; GRANT a `limen_lab`)
- Modify:
  - `src/limen/cli/lab.py`: `limen lab pause|resume`; `_ciclo` non prende corse nuove se `paused`;
  - `src/limen/lab_api/mcp.py`: strumenti `lab_add`, `lab_cancel`, `lab_retry`, `lab_decide`, `lab_params_approve`, `lab_params_rollback`, `lab_pause`, `lab_resume`, ciascuno con il parametro `admin_token`;
  - `src/limen/lab_api/rest.py`: lo stato di pausa in `/api/lab/stato`;
  - SPA `LabStato.tsx`: mostra «in pausa».
- Test: `tests/unit/test_lab_control.py`, `tests/unit/test_lab_api.py`

**Interfaces:**
- Produces: `async def is_paused() -> bool`; `async def set_paused(paused: bool, actor: str) -> None`; `async def record_action(actor: str, action: str, target: str, detail: Mapping[str, Any]) -> None`.

- [ ] **Step 1:** Scrivi i test:
  - `test_paused_queue_starts_nothing_but_running_finishes`;
  - `test_write_tools_disabled_without_token` (env vuoto ⇒ gli strumenti non sono registrati);
  - `test_wrong_token_refused_same_message` (stesso testo d'errore per token assente e sbagliato, nessuna scrittura);
  - `test_every_action_recorded`.
- [ ] **Step 2:** Esegui i test. Atteso: FAIL. Implementa. Il controllo del token è a tempo costante (`hmac.compare_digest`) su `MCP_ADMIN_TOKEN`. Esegui i test e i gate. Atteso: PASS.
- [ ] **Step 3:** Commit `feat(lab): pausa della coda e strumenti MCP di supervisione (migr. 126) (#884)`.

### Task 10: Correzione dei fatti con registro

**Files:**
- Create: `src/limen/data/migrations/127_event_corrections.sql` (tabella `event_corrections`: `id`, `event_id`, `field`, `old_value jsonb`, `new_value jsonb`, `reason`, `actor`, `at`), `src/limen/data/repos/event_corrections_repo.py`
- Modify: `src/limen/lab_api/mcp.py` (strumento `lab_correct_event`, protetto dal token), `src/limen/cli/lab.py` (`limen lab correct-event ID --field F --value V --reason R`)
- Test: `tests/integration/test_event_corrections.py`

**Interfaces:**
- Produces: `async def correct_event(event_id: str, field: Literal["occurred_at","istat_code","duplicate_of","independent"], new_value: Any, reason: str, actor: str) -> None`. Applica la modifica a `verifiche_eventi` e scrive la riga di registro nella stessa transazione.

- [ ] **Step 1:** Scrivi i test:
  - `test_correction_logged_with_old_value`;
  - `test_unknown_field_rejected`;
  - `test_catalogue_fingerprint_changes_after_correction`: la misura successiva vede la verità cambiata.
- [ ] **Step 2:** Esegui i test. Atteso: FAIL. Implementa. Esegui l'integrazione da sola. Atteso: PASS.
- [ ] **Step 3:** Commit `feat(lab): correzioni del catalogo con registro (migr. 127) (#884)`.

### Task 11: API in sola lettura e confini in CI

**Files:**
- Create: `tests/unit/test_service_boundaries.py`
- Modify:
  - `CLAUDE.md`: le righe «Three cadences», «APScheduler … worker», «Lab parameters (#880)», «LLM is non-authoritative», «Prompts are per hazard», più una riga nuova per i tre ruoli;
  - `.claude/rules/scheduler.md`, `.claude/rules/llm.md`;
  - `docs/architecture.md`: l'ADR del livello d'allerta per comune.

**Interfaces:**
- Produces:
  - `ALLOWED_LIVE_READS = {"limen.api.endpoints.radar", "limen.api.endpoints.weather", "limen.api.endpoints.tiles", "limen.api.endpoints.alerts", "limen.api.endpoints.installazione", "limen.api.endpoints.risk"}`, la lista che può solo accorciarsi;
  - `AI_MODULES = ("limen.agents.chat_agents", "limen.agents.llm_factory", "limen.agents.grounding")`.

- [ ] **Step 1:** Scrivi i test (con AST, senza importare i moduli):
  - `test_api_endpoints_do_not_import_collectors` (eccetto `ALLOWED_LIVE_READS`);
  - `test_core_and_api_do_not_import_ai` (eccetto `deterministic_briefing`);
  - `test_lab_does_not_import_persist_or_dispatch`;
  - `test_api_writes_only_allowed_routes`: le rotte POST sono esattamente `/api/contributi`, `/api/sensori/registrazione`, `/api/installazione/*`, `/a2a`.
- [ ] **Step 2:** Esegui i test. Atteso: PASS se i task precedenti hanno rispettato i confini; altrimenti correggi il codice, non il test.
- [ ] **Step 3:** Aggiorna `CLAUDE.md`, le regole e l'ADR. Esegui i gate. Fai rivedere a `invariant-reviewer` l'intero branch.
- [ ] **Step 4:** Commit `docs(rules): tre ruoli, ADR dell'allerta per comune, confini in CI (#884)`.

### Task 12: Rilascio e documentazione

**Files:**
- Modify:
  - libro: `docs/book/07-come-gira.md`, `11-architettura-evolutiva.md`, `23-laboratorio-ricerca-ai.md`, `06-ml-e-ai.md`, `02-le-librerie.md`, `index.md`, `appendice-d-gap.md`, e i passaggi su worker e lab in `03`, `13`, `17`, `21`, `22`;
  - `README.md`, `docs/ml.md`;
  - `docs/guida/*.md` (IT e EN, con la skill `limen-wiki`);
  - `/Users/gzileni/Git/agent-engineering-studio.github.io/src/components/ProjectsSection.astro` (PR separata in quel repository).

- [ ] **Step 1:** Distribuisci i passi in ordine dal worktree `limen-stack`: Task 1, poi 2-4 con `ALERTS__LEVEL=cell`, poi 5-10, controllando dopo ogni deploy che le migrazioni siano applicate. Avvia `limen-lab-agents`.
- [ ] **Step 2:** Confronta per 3 giorni, in sola lettura, il carico di `comune_alerts` (`horizon_h=0`, base dello YAML) con le allerte per cella dello stesso periodo. Se il carico per comune non supera il tetto del 10 %, imposta `ALERTS__LEVEL=comune` nel `.env` di `limen-stack` e ricrea `core`.
- [ ] **Step 3:** Aggiorna libro, README, documenti, guida e scheda del sito con i nomi `limen-core` / `limen-lab` / `limen`. Il workflow `docs.yml` pubblica su GitHub Pages; controlla che la pagina risponda.
- [ ] **Step 4:** Chiudi le voci sotto #884 e #866 con il commento dei residui. Nessuna issue nuova.
