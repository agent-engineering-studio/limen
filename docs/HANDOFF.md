# Handoff — passaggio al server dedicato (2026-07-22)

> Documento di continuità per le sessioni di **Claude Code sul nuovo server**.
> Le *memorie* di Claude sono locali alla macchina (`~/.claude/projects/.../memory/`)
> e **non si trasferiscono** con la repo: tutto ciò che serve ricordare è
> ricopiato qui. Leggi anche `CLAUDE.md` (invarianti di progetto) e `README.md`.

---

## 0. La prima cosa da fare sul nuovo server

`./scripts/nuovo_host.sh --controlla`, poi `--ripristina` (dal backup
notturno, #304) o `--da-zero` (#306): fa da solo i passi sotto che riguardano
cartelle, volumi, ripristino e avvio. `docs/manual.md`, «Installing on a new server».
Per la pubblicazione su una VPS con dominio (preventivo, go/no-go del disco,
ripristino, gateway senza GPU, settimana in parallelo, cutover e rollback):
[`pubblicazione-vps.md`](./pubblicazione-vps.md). Le altre azioni rimaste
dell'epica #618: [`esercizio-e-comunita.md`](./esercizio-e-comunita.md),
[`opendecision.md`](./opendecision.md), [ADR 0002](./adr/0002-account-e-contributi.md).
I residui dell'epica master #884 (servizi esterni giù, librerie da
rilasciare e adottare, misure da fare, cancelli UI, verità nel laboratorio):
[`residui-master.md`](./residui-master.md).
La verifica della SPA nel browser (G0/G1/G5 dell'epica #848: screenshot per
viewport e tema, tastiera, axe-core, tempi), con i difetti trovati e non
ancora corretti: [`verifica-ui-2026-12.md`](./verifica-ui-2026-12.md).

1. **Una sola radice per i dati (#302)**: `DATA_ROOT` nel `.env`
   (assoluta), con sotto `datasets/ reports/ mlruns/ models/ geoserver/ osm/
   sealing/ radar/` — l'albero completo è in testa a `.env.example`. Copiare
   la cartella e cambiare quella riga basta: compose, `scripts/stack.sh` e
   `scripts/load_static_data.sh` ricavano i path da lì (DTM, CORINE e geolitologia li
   cercano in `GEOSERVER_SHAPEFILE_DIR`, o in `$DATA_ROOT/geoserver`).
   Gli shapefile di quella cartella non vanno più copiati: IFFI, mosaici PAI e
   idraulico, confini ISTAT, CORINE 2018 e geolitologia li scarica
   `limen geodata-sync` (passo 3/7 di `scripts/load_static_data.sh`, ~3,3 GB la prima volta) e
   `geoserver-init` li carica nel PostGIS di GeoServer (passo 4/7). Lo stesso
   comando costruisce il raster CORINE per cella (`clc2018_it_100m.tif`,
   identico pixel per pixel a quello fatto con `gdal_rasterize`) e, se
   `LIMEN_DEM_RASTER` non punta già a un file, scarica il DTM a 5 m da Zenodo
   (HR-DTM IRPI-CNR v1.2, 22 GB, ripresa e md5): sul server nuovo non si
   copia niente a mano.
   Le variabili specifiche (`LIMEN_DEM_RASTER`, `LIMEN_DATASETS_DIR`, …)
   restano override; vuote, gli slot mancanti degradano e il bootstrap logga
   `static_bootstrap.skip`. Il server attuale le ha ancora esplicite nel
   `.env`. Anche `GEOSERVER_SOURCE__DB_DSN` va aggiornato all'host del DB
   GeoServer.
2. **Docker su Linux x86**: usare l'immagine PostGIS ufficiale `postgis/postgis:16-3.5`
   (su Apple Silicon serviva `imresamu/postgis-arm64` via `LIMEN_TEST_POSTGIS_IMAGE`
   / `POSTGIS_BASE`; sul server dedicato x86 non serve l'override).
   > Gli errori I/O di Docker visti in locale erano **disco pieno**, non bug —
   > sul server con più spazio dovrebbero sparire.
3. **Storage: Postgres è su dischi meccanici, l'NVMe è inutilizzato** (misurato
   il 2026-09-02 sul server dedicato). `/var/lib/docker` è su
   `vg1-lv_docker`, stripe LVM di tre HDD (Toshiba DT01ACA2, WD15EADS,
   ST2000DM001); i due NVMe (Samsung 512 G, Crucial P3 500 G) ospitano solo
   `/`, `/srv/models` e un `/srv/wal` da 32 G evidentemente predisposto per il
   WAL e mai collegato. `pg_test_fsync`, host scarico:

   | Percorso | Device | `fdatasync` |
   |---|---|---|
   | `/` | NVMe | 884 ops/s (1.1 ms) |
   | `/var/lib/docker` (dati Postgres) | stripe HDD | 76 ops/s (13 ms) |
   | `/srv/appdata` (repo) | stripe HDD | **0.69 ops/s (1.45 s)** |

   Conseguenze concrete: `initdb` esegue migliaia di fsync singoli e sull'HDD
   **non completa** entro la wait strategy dei testcontainers (verificato: con
   `POSTGRES_INITDB_ARGS=--no-sync` lo stesso container è pronto in 10 s; con
   fsync attivo resta bloccato oltre 3 minuti a 0% CPU). Per questo il datadir
   dei test è su **tmpfs** in `tests/conftest.py`: il cluster è usa-e-getta,
   la durabilità non serve.

   Per il DB operativo la leva è `LIMEN_PGDATA_DIR` (compose dev/demo): puntalo
   a una directory su NVMe. La migrazione richiede fermo servizio —
   `docker compose stop postgres`, copia di `limen-pgdata/_data` sulla nuova
   path, riavvio — quindi va pianificata, non fatta di corsa.

   ⚠️ **La causa a monte è `sdb` (WDC WD15EADS-11P, seriale WD-WMAVU1961972):
   un disco moribondo.** `iostat -dx`, due campioni a sistema quasi scarico:

   | Disco | `w_await` | `f_await` (flush) | `%util` a ~5 write/s |
   |---|---|---|---|
   | sda (Toshiba) | 3.6 ms | 4.1 ms | 1% |
   | **sdb (WD Green)** | **453 → 2248 ms** | **607 → 978 ms** | **100%** |
   | sdc (Seagate) | 7.9 ms | 7.7 ms | 2% |

   Tutti gli LV di `vg1` sono in stripe sui tre dischi, quindi **ogni** fsync
   su `/var/lib/docker` e `/srv/appdata` attende `sdb`: da qui l'`initdb` che
   non finisce, i seed lentissimi e l'fsync da 1.45 s. Non è un problema di
   configurazione Docker né di kernel.

   Ordine di intervento consigliato:
   1. `LIMEN_PGDATA_DIR` su un percorso in `vg0` (NVMe) — sposta il DB fuori
      dallo stripe malato senza toccare i dischi.
   2. Sostituire `sdb`, o evacuarlo con `pvmove /dev/sdb` e `vgreduce` se c'è
      spazio libero sugli altri PV.
   3. `apt install smartmontools && smartctl -a /dev/sdb` per la conferma
      formale (SMART non è installato sull'host).
4. **Bring-up**: `docker compose -f infra/docker/docker-compose.dev.yml up -d --build` → `uv run limen seed` (o `uv run limen migrate`) → `uv run limen seed-municipalities`
   (serve `GEOSERVER_SOURCE__DB_DSN`).

---

## 1. Stato del progetto (tutto su `main`, branch puliti locale+remoto)

Versione: implementazione completa, in fase di test. Feature mergiate di recente:

- **Incendio operativo** (2026-09-05, issue #61 + #62, PR #95 + questa).
  Il secondo pericolo di Limen è abilitato: catena FWI di Van Wagner (1987)
  verificata sul giorno di riferimento pubblicato a 1e-9, motore
  `FWI × (base + combustibile + pendenza)`, step `FwiUpdate` nello sweep orario
  e in quello previsionale, `limen fwi-backfill`, `limen backtest-wildfire`,
  palette dedicata sulla mappa.

  **Due cose da sapere prima di guardare la mappa incendio:**
  1. `landuse_code` (CORINE) e `slope_deg` (DEM) sono vuoti nella maggior parte
     dei deployment, quindi il termine di terreno è **costante** e la mappa
     incendio coincide con la mappa FWI. È il prodotto che EFFIS pubblica per
     l'Europa — utile, ma non è rischio modulato dal territorio. Il caricamento
     è dati, non codice: `LIMEN_CORINE_RASTER` e il DEM.
  2. La catena parte dai valori standard e il Drought Code ha ~52 giorni di
     memoria: le prime settimane il breakdown porta `spinup: true` e il popup
     lo dichiara. `limen fwi-backfill` ricostruisce la storia dall'archivio
     ERA5 e va eseguito prima di mettere la mappa davanti a un operatore.

  **Backtest su ground truth vero**: EFFIS è pubblico e non richiede
  credenziali. Per un anno il client ha creduto il contrario perché parlava
  dialetto GeoServer a un servizio MapServer — vedi l'invariante «EFFIS is
  MapServer» in CLAUDE.md. Misurato su Basilicata con perimetri reali: hit
  rate **79 %** contro un tasso di base del **43 %** nel 2025 (1.82 volte),
  **100 %** contro **28 %** nel 2024 (3.61 volte), preavviso medio ~55 h.

- **Fase 1 hazard-agnostic COMPLETA** (2026-09-05, epic #57, PR #88 #89 #91 #92
  #93 + #94). L'architettura è multi-rischio nella struttura: `hazard_type`
  attraversa tabelle, viste, API, MCP e A2A. Aggiungere un pericolo è **uno
  YAML in `config/hazards/` più una registrazione nel registry**, senza
  toccare workflow, API o persistenza — è il criterio di accettazione
  dell'epic, e la Fase 2 lo ha messo alla prova aggiungendo l'incendio.
  Cosa sapere prima di abilitarne un secondo:
  1. serve `config/hazards/<hazard>.yaml` **completo**: #84 ha rifiutato di
     proposito un file di blocchi condivisi, perché soglie di classe e
     mappatura di allerta sono per-pericolo nella sostanza;
  2. vanno rivisti i **sei oggetti dipendenti** da `mv_latest_risk`
     (migrazioni 016, 018, 019, 020, 023, 026), tutti fissati su `landslide`
     perché con un solo pericolo nulla si rompe a runtime e un errore
     resterebbe invisibile fino alla Fase 2;
  3. `mv_comune_risk` e il report nazionale restano mono-rischio: il loro
     `exposure_rank` legge una chiave che solo il breakdown delle frane ha
     (#58, Fase 4). API e tool MCP **rifiutano** un pericolo diverso lì,
     invece di restituire numeri delle frane sotto un'altra etichetta, e la
     SPA lo dichiara con `LandslideOnlyBadge`. La mappa invece segue il
     selettore dalla Fase 2, passando da `risk_at(z,x,y,hours_ago,hazard)`;
  4. gli step condivisi del workflow girano una volta per *(pericolo, AOI)*,
     non una per AOI: con due pericoli i fetch meteo e GloFAS raddoppiano.
     Condividerli richiede di spezzare la pipeline in prefisso territoriale e
     code per pericolo. Documentato nella docstring di
     `build_hazard_workflow`, non fatto a metà.

- **Fase 1a multi-hazard + partizionamento** (2026-09-04, issue #82, epic #57;
  assorbe #79) — migrazioni `028_multi_hazard_partitioned.sql` e
  `029_risk_at_stable_order.sql`. `hazard_type` su `risk_assessments`,
  `model_runs`, `norm_stats`, `training_samples`, `alert_dispatches`,
  `forecast_dispatches`; tabella di lookup `hazards` (solo `landslide`
  abilitato). `mv_latest_risk` ha ora una riga per *(cella, hazard abilitato)*
  e le sei viste/funzioni a valle sono fissate su `landslide`, quindi i numeri
  della mappa pubblica non cambiano. `risk_assessments` e `model_runs` sono
  partizionate per giorno su `computed_at`: la retention elimina partizioni.
  **Tre difetti pre-esistenti corretti nello stesso passaggio** (dettaglio in
  §2). Verificato sui dati reali del server: 3 418 556 righe conservate,
  `mv_latest_risk` identica byte per byte, `v_region_tiles` identica,
  migrazione applicata in 1 min 53 s.

- **Gateway di inferenza self-hosted** (2026-09-03, `ee83f2f`) — tutto il
  traffico LLM passa dal gateway LiteLLM su `:8091`; mai llama-swap (`:8083`) o
  colibrì (`:8070`) diretti. `LLM__MODELS__*` ora funziona sui motori locali
  (dietro il gateway i nomi dei modelli sono chiavi di routing arbitrarie), ma
  onora **solo i ruoli dichiarati** in environment: i default del codice sono id
  Claude che il gateway rifiuterebbe con 400. Timeout 600→120 s + override
  per-ruolo. Nuovo `limen llm-check`. Evento unico `llm.fallback` quando un ruolo
  ripiega sul deterministico. **`quality-local`/`glm52` vietati sui percorsi
  sincroni con rifiuto all'avvio** (vedi §5). Tutte le porte pubblicate su
  `127.0.0.1`. Doc: `docs/inference.md`.
  Repo collegati: `mcp-geo-server` `7ad6189` (provider `openai`),
  `aes-inference-lab` `ec9824a` (alias `glm52`).
- **`make build` copre tutto lo stack** (2026-09-03, `19fa2ca`) — spazza demo +
  geoserver + observability in due passi (build per le proprie,
  `pull --ignore-buildable` per terze parti e cross-repo). `COMPOSE_BUILD` è
  separato da `COMPOSE_ALL` di proposito — `make build` deve *vedere*
  observability, `make up` non deve *avviarlo*.
  Dall'11/12/2026 il Makefile ha solo `build`, `up`, `down`, `deploy` e i
  gate: `make build` è `scripts/stack.sh build` (da GHCR con
  `LIMEN_IMAGE_PREFIX`, altrimenti costruite qui), e `build-images` non c'è
  più.
- **Autenticazione utente: RIMOSSA** (epic #69, figlie #70-#73). L'auth su
  database della #49 (PR #50-53) è stata smontata per intero: via
  `src/limen/auth/`, gli endpoint `/api/auth/*` e `/api/admin/*`, il seam SPID,
  `limen create-admin`, `AuthSettings`/`SpidSettings` e le pagine `#/accedi`,
  `#/registrati`, `#/verifica`, `#/admin`. Tabelle `users`, `auth_codes`,
  `sessions` droppate dalla **migrazione 045** (la 025 non è stata toccata:
  checksum). CORS torna a `["*"]` — `allow_credentials=True` esisteva solo per
  il cookie di sessione.
  **Perché**: Limen è una dashboard cartografica pubblica, il login proteggeva
  la pagina e non i dati (le API erano già aperte, un `curl` otteneva tutto), e
  teneva dati personali di cittadini custoditi da una PA senza una funzione che
  lo giustificasse — con registrazione pubblica aperta di default.
  Il lancio manuale di uno sweep resta su CLI (`limen monitor-once`) e su MCP
  con `MCP_ADMIN_TOKEN`, fail-closed.
  **Non reintrodurla** per un'area operatori ipotetica: è il future-proofing
  che `CLAUDE.md` vieta. Il lavoro della #49 è recuperabile da git, e se
  nascerà un'area per operatori di Regione o Protezione Civile allora SPID/CIE
  avrà senso.
- **A2A (Agent2Agent) + OpenClaw** (issue #3, PR #48) — Agent Card
  `/.well-known/agent-card.json` + endpoint JSON-RPC `/a2a` (message/send,
  message/stream SSE, tasks/get|cancel, push), task in `a2a_tasks`. Tool MCP
  admin `tool_build_report`/`tool_forecast_history` (fail-closed su
  `MCP_ADMIN_TOKEN`). `scripts/setup_openclaw.sh` registra `limen-ops`.
  Pagina UI **Integrazioni** (`#/integrazioni`). Guida: `docs/openclaw.md`.
- **Aggregazione per comune** (PR #54) — `mv_comune_risk` (specchio di
  `v_region_tiles`): classe della peggior cella + profilo + classifica per
  esposizione. `comuni` + `cell_comune` popolati da `limen seed-municipalities`; refresh
  agganciato a `refresh_mv_latest_risk()`. Superfici: mappa (choropleth comune
  zoom 7–11 + badge celle-in-allerta solo High+ + drill-down), sidebar +
  classifica comuni, REST `/api/comuni` + `/api/comune/{istat}`, tool MCP/A2A
  `top_comuni`/`comune_risk`, sezione report, comune negli alert. Migrazione
  `026_comuni.sql`. Spec+piano in `docs/superpowers/`.
- **Flood forecast** (issue #8) — componente H dinamico multi-sorgente
  (OpenMeteo Flood/GloFAS + Marine + pericolosità ISPRA); `ENABLE_FLOOD_FORECAST`
  **ON di default**. Progetto riposizionato come rischio **frane + inondazioni**
  (fiumi/laghi/mare) in UI/README/docs.
- **Trend forecast** — `limen forecast-history` persiste il trend +24/48/72h in
  `risk_assessments` (horizon `+Hh`); sparkline in sidebar + grafico nel report
  statico. Popolato per tutte le 20 AOI il 2026-07-21.

**Ultima migrazione applicata: `026_comuni.sql`.** Le migrazioni sono immutabili
una volta applicate (checksum SHA-256) — mai editarle, aggiungerne di nuove.

---

## 2. Lavoro in sospeso / da riprendere

### Rete dei sensori dei cittadini (epic #247, stato al 2026-10-15)

Fatte: **#260** (broker MQTT con mTLS e pagina `#/sensori`, PR #261), **#251**
(livelli di fiducia) e **#262** (scadenza delle misure), entrambe nella PR #263.
Prossima: **#252**, l'ingestore del protocollo v2 (SenML su `limen/v2/{id}/obs`).

**Il broker gira fuori dal repo, e un trasloco di server deve portarselo:**

- CA e certificati stanno in `LIMEN_SENSORI_DIR=/srv/data/limen-sensori`. La
  chiave della CA (`ca/ca.key`) **non è nel repo**. Dalla #304 la CLI dell'host
  la salva cifrata sul bucket del backup dopo ogni firma e revoca (`limen
  sensore backup-ca`, passphrase in `BACKUP__PASSPHRASE_CA`, da tenere anche
  fuori dal server); la copia locale `/srv/backup/limen-sensori/ca` resta un di
  più. Su un server nuovo: `limen sensor restore-ca --dir
  "$LIMEN_SENSORI_DIR"`, poi `scripts/sensori_ca.sh init` (tiene la CA e rifà
  con lei le credenziali di broker e ingestore, l'ACL e la CRL) e il broker
  (`docker compose $(scripts/env.sh args) -f infra/docker/docker-compose.sensori.yml --profile sensori up -d`). Se la perdi devi ricertificare tutti i dispositivi.
- Lo **stato del database** si salva ogni notte sullo stesso bucket (#304):
  `docs/manual.md`, «Backup and restore». Senza `BACKUP__BUCKET` nel `.env` il notturno
  lo salta, e dopo 36 ore lo sweep logga `integration.degraded label=backup.stale`.
- La CRL dalla #306 vale dieci anni e si rigenera a ogni revoca: niente più
  cron mensile. Una volta dopo il deploy `scripts/sensori_ca.sh crl`, poi si toglie la
  riga dal crontab. Se la CRL scade, il broker rifiuta tutti i dispositivi.
- nginx: `/etc/nginx/mqtt-sensori.stream.conf` è incluso in fondo a
  `nginx.conf`, fuori da `http {}`. La porta 8883 è aperta su ufw.
  **L'inoltro sul router manca ancora.** Si può rimandare finché non esiste
  l'ingestore v2.
- Verifica: `scripts/sensori_broker_check.sh`, 6 controlli dal lato dell'attaccante.
  Procedure in `docs/runbook.md` § «Broker MQTT dei sensori».

**Livelli di fiducia** (migrazione 075):

- Nello scoring entra solo `livello = 2`, cioè i dispositivi istituzionali.
  Il default della colonna è 0, e `upsert_many` non sovrascrive il livello.
- Le misure contano solo se l'ultima osservazione è entro
  `IOT__MAX_AGE_MINUTES` (120).
- Dettagli in `docs/iot.md`.

**Test rosso solo in locale:** `test_nightly_pipeline::test_every_step_gets_its_own_tracked_row`
fallisce anche su `main`, perché lo step `radar_archivio` scrive in
`/var/lib/limen`. In CI passa. Deselezionalo in locale.


### Difetti pre-esistenti corretti in #82 (da tenere a mente)

1. **La retention di `risk_assessments` non era mai girata.**
   `_purge_old_assessments` in `api/jobs/cache_cleanup.py` era definita ma
   nessuno la chiamava, quindi la tabella che cresce di ~15 GB/giorno non
   veniva mai potata. Ora entrambe le tabelle calde passano da
   `drop_expired_partitions()` dentro `run_cache_cleanup_job`.
2. **Il debounce del refresh era inerte dalla migrazione 026.** La 017 aveva
   introdotto la finestra di 5 minuti su `mv_refresh_state`; la 026 ha
   ridefinito `refresh_mv_latest_risk()` per agganciare il rollup comunale
   copiando il corpo dalla 007 e perdendo il debounce. Da allora *ogni*
   chiamata di PersistResult rifaceva un refresh completo di 312k righe più
   quello comunale, venti volte per sweep nazionale. Il debounce è
   ripristinato; i test che si aspettano un refresh immediato azzerano
   `mv_refresh_state` (il fixture `reset_db` lo fa da solo).
3. **`DB__COMMAND_TIMEOUT_SECONDS` (30 s) uccideva le migrazioni lunghe.**
   Nessuna migrazione lo aveva mai superato finché la 028 non ha dovuto
   copiare 3,4 milioni di righe: la transazione veniva annullata a metà e
   sembrava una migrazione rotta. `data/migrate.py` ora applica ogni file con
   `_APPLY_TIMEOUT_SECONDS = 1800`.

### Da sapere sulle partizioni

- Le partizioni giornaliere vanno create **prima** che uno sweep scriva. Le
  crea il job `limen-partitions` (registrato **sempre**, ogni
  `SCHEDULER__PARTITIONS_INTERVAL_HOURS`, default 6), più un tentativo
  best-effort all'avvio dell'API e `uv run limen partitions` a mano. Non
  rimetterle dentro il job di cache-cleanup: quello **non viene registrato**
  con `SCHEDULER__CACHE_CLEANUP=pg_cron`, e la retention resterebbe ferma.
  Righe in `risk_assessments_default` sono un difetto, non uno stato normale:
  la retention non le raggiunge. Il log `partitions.default_not_empty` le
  segnala.
- **Primo aggiornamento a limen-core (#884)**, prima di `make deploy`
  (che ora porta anche `lab-agents`):
  `grep -q DB__LAB_AGENTS_PASSWORD .env || echo DB__LAB_AGENTS_PASSWORD=$(openssl rand -hex 24) >> .env`;
  poi `docker stop limen-lab-updater limen-lab limen-lab-api` per la durata del primo deploy e
  `docker start limen-lab limen-lab-api limen-lab-updater` a `limen-core` sano. Se
  `limen-worker` è ancora in `docker ps`, `docker rm -f limen-worker`
  (`make up` e `make deploy` usano `--remove-orphans`). `limen serve`
  richiede lo schema completo: `limen migrate`. Prima del deploy,
  `EXPLAIN ANALYZE` di `_OBSERVED_SQL`/`_CELLS_SQL` su una copia di
  produzione, mai in produzione. `ALERT__LEVEL=comune` va acceso in un'ora
  calma: al primo sweep parte ogni comune già in allerta, e dal livello di
  bypass in su (`NOTIFICATIONS__RATE_LIMIT__BYPASS_LEVEL`) scavalca il tetto
  orario. Dettagli in `docs/runbook.md`.
- **`lab-agents` segue core, non main (R39)**: la sua immagine è
  `api:${LIMEN_IMAGE_TAG}` come `core` e `api`, e `lab-updater` ricrea solo
  `lab` e `lab-api`. Prima seguiva `LIMEN_LAB_IMAGE_TAG` e, con `latest` davanti
  al database, ripartiva ogni cinque minuti.
- Il container `worker` si chiama ora `core` (`limen-core`, #884): applica
  lui le migrazioni, le password dei ruoli e il database di MLflow, e l'API
  aspetta lo schema. Lo stack è in `docker-compose.backend.yml` e
  `docker-compose.frontend.yml`, inclusi dal demo.
- Quando #77 sposterà lo scheduler nel processo `worker`, il gancio
  best-effort che oggi sta nel lifespan dell'API va portato lì: il primo tick
  del job è differito di `SCHEDULER__PARTITIONS_INTERVAL_HOURS`, quindi senza
  il gancio all'avvio le partizioni nascerebbero solo dopo 6 ore.
- I confini delle partizioni sono in **UTC** (`now() AT TIME ZONE 'UTC'`), non
  nel TimeZone della sessione: altrimenti su un server non-UTC il giorno a cui
  una riga appartiene e il giorno che dà il nome alla partizione divergono.
- `refresh_mv_latest_risk()` restituisce il timbro del debounce in caso di
  errore, così un fallimento transitorio non silenzia i retry per 5 minuti.
  `limen seed-municipalities` chiama `refresh_mv_comune_risk()` **diretto**: passare
  dalla catena con debounce rendeva la prima popolazione un no-op silenzioso.
- `risk_at()` ordina le feature per `cell_id` (migrazione 029): senza
  quell'ordine i byte del tile dipendevano dall'ordine fisico delle righe,
  quindi cambiavano dopo un `VACUUM FULL` o una ricostruzione della tabella a
  contenuto identico, rendendo inutile qualsiasi ETag.

### Da fare adesso — gateway di inferenza (2026-09-03)

Il codice è su `main` in tutti i repo coinvolti. **Due azioni restano fuori
dalla portata di una sessione Claude** (servono root / accesso al server), più
una che dipende da un altro repo.

1. **[BLOCCANTE, serve `sudo`] Rendere `glm52` sul gateway in esecuzione.**
   `setup/etc/litellm/config.yaml` in `aes-inference-lab` è il *template*:
   `/etc/litellm/config.yaml` viene generato da lì con `envsubst`
   (`setup/scripts/40-install-services.sh:122`). Finché non lo rendi, il gateway
   continua ad annunciare 6 modelli e `glm52` non esiste per nessun client.
   ```bash
   cd /srv/appdata/git/aes-inference-lab && git checkout main && git pull
   sudo bash setup/scripts/40-install-services.sh   # riavvia solo le unit cambiate
   curl -s http://127.0.0.1:8091/v1/models \
     | python3 -c 'import sys,json; print([m["id"] for m in json.load(sys.stdin)["data"]])'
   ```
   Lo script riavvia solo le unit il cui file è cambiato, quindi colibrì e i suoi
   ~10 GB **non** vengono ricaricati.

2. **[BLOCCANTE] Applicare limen sul server e verificare dal container.**
   Il cambio di `ports:` richiede `up -d`, non `restart`.
   ⚠️ **Le porte ora sono su `127.0.0.1`.** Se raggiungi API o frontend da
   un'altra macchina senza reverse proxy, servono `LIMEN_API_BIND=0.0.0.0` /
   `LIMEN_FRONTEND_BIND=0.0.0.0` in `.env` **prima** di ricreare i container,
   altrimenti il servizio sparisce dalla rete e sembra un guasto.
   ```bash
   git checkout main && git pull
   printf 'LLM__LLAMACPP_BASE_URL=http://127.0.0.1:8091\nAPI_LLM_LLAMACPP_BASE_URL=http://host.docker.internal:8091\n' >> .env
   docker compose -f infra/docker/docker-compose.demo.yml up -d --build api
   docker compose -f infra/docker/docker-compose.demo.yml exec api limen llm-check
   ss -tlnp | grep -E '5432|1883|7800|8080'   # atteso 127.0.0.1, non 0.0.0.0
   ```
   `llm-check` va eseguito **dentro** il container: da host `127.0.0.1` funziona
   e dal container no, quindi una verifica da host non prova niente.

3. **[FATTO — resta solo `up -d`] Immagini GeoServer.** Pubblicate su GHCR il
   2026-09-03 (run `33781145378`, `:latest` 16:54 + `:bootstrap` 17:06,
   multi-arch, CI verde: **93 passed, 2 skipped**). Verificato **dentro
   l'immagine pubblicata** che `GEO_LLM_PROVIDER=openai` costruisca un
   `OpenAIChatClient`, non solo nel sorgente. `make build` le scarica già, quindi
   sul server basta `up -d`.
   Nota: sono **due tag distinti** — `geoserver-mcp` usa `:latest`,
   `geoserver-webui` e `geoserver-init` usano `:bootstrap`. Ricostruirne uno solo
   lascia metà dello stack sul codice vecchio senza un errore evidente.

4. **[BLOCCATO da un altro repo] Grounding KG.** Applicata l'**opzione B**: il
   sidecar non è più un servizio dei compose di Limen (`74a69de`) — quell'entry
   non era mai stata avviabile (immagine `knowledge-graph:latest` inesistente,
   `neo4j`/`redis` non definiti, `host.docker.internal` senza `extra_hosts`).
   Lo stack KG gira dal suo repo; Limen punta solo `KG__BASE_URL`:
   ```bash
   # nel repo knowledge-graph
   docker compose -f docker-compose.ghcr.yml up -d
   # in limen/.env
   KG__ENABLED=true
   API_KG_BASE_URL=http://host.docker.internal:8000
   ```
   ⚠️ **Non funzionerà finché knowledge-graph#7 non è risolta.** Catena
   verificata: la CI di quel repo è rossa (`ruff` non pinnato, `requirements.txt`
   dichiara `ruff>=0.4.0` e la CI risolve alla 0.16.1 → 21 rilievi su codice
   preesistente), `docker-publish` è **gated sulla CI** via `workflow_run`,
   quindi è `skipped` e **`kg-api:latest` è ancora costruita da `eab6c0b`
   (11 giugno)**. Il provider llama.cpp/OpenAI è su `main` (PR #5) ma non
   nell'immagine: chi la usa ottiene il comportamento pre-#5, solo Ollama, senza
   alcun segnale. Issue aperte: **#7** (blocco CI, con i 21 rilievi elencati) e
   **#6** (provider `openai` di prima classe — il `llamacpp_provider` parla già
   OpenAI su `/v1`, manca solo che si chiami come ciò che fa).

5. **Ruolo asincrono per colibrì — progettato, non implementato.** Un modello che
   genera in decine di minuti è un modello *batch*: serve un ruolo dedicato
   (`report`/`deep_analysis`) fuori da `LLM__MODELS__*` con allowlist propria, un
   job asincrono che lo invoca, ed esito **persistito** con stato
   `pending`/`done`/`failed` letto da un endpoint che risponde subito. Design
   completo in `docs/inference.md` §«Come si userà colibrì». Finché non esiste,
   colibrì è inutilizzabile da Limen **per costruzione** — ed è il comportamento
   voluto.
6. **Mode-change fantasma nei repo affiancati.** `mcp-geo-server` (47 file) e
   `knowledge-graph` (182 file) hanno file passati da `100644` a `100755` —
   artefatto della migrazione, 0 righe di differenza. Sporcano `git status` e
   hanno già bloccato due `git switch`. Fanno anche scattare `EXE002` in ruff
   locale (eseguibile senza shebang), gonfiando il conteggio errori rispetto
   alla CI: 69 invece di 21. Rimedio: `git config core.fileMode false` in quei
   repo. Non applicato: è una scelta sulle copie di lavoro locali.

### Trappole in cui sono già caduto (leggere prima di indagare)

- **`git fetch` fallisce in silenzio se il remote è SSH.** In questa sessione
  `origin` di `limen` e `mcp-geo-server` è `git@github.com:` e la chiave non è
  caricata nella shell, quindi `git fetch origin` esce con errore e i ref
  `origin/*` restano **vecchi**. Mi ha portato a leggere `git show main:file` su
  un `main` di tre mesi prima e a dichiarare assente una feature che c'era.
  Sempre `git -c credential.helper='!gh auth git-credential' fetch https://...`
  e verificare la sha prima di concludere qualcosa su un altro branch.
- **`pkill -f "<pattern>"` uccide la propria shell** quando il pattern compare
  nella command line del `bash -c` che lo contiene. Ha ammazzato tre run di
  test/mypy lasciando processi orfani che scrivevano sullo stesso file di
  output, con risultati incoerenti. Usare i PID.
- **Un file di output vuoto non è un pass.** Un `mypy` troncato da `timeout`
  esce 124 e non scrive niente: identico a "nessun errore". Controllare sempre
  il codice di uscita, non la dimensione del file.

### Backlog precedente

- **Pulizia disco (dataset statici)** — sul Mac occupavano ~93 GB, rigenerabili e
  non versionati (solo `data/README.md` è in git). Sul nuovo server con più spazio
  è meno urgente, ma per riferimento:
  - `mcp-geoserver/data-processed/hrdtm5m.tif` (40G, DEM processato, rigenerabile
    dal grezzo; montato RO nei container GeoServer).
  - `mcp-geoserver/data/HRDTM5m.tif` (21G grezzo, referenziato da `.env`).
  - `limen/data/` (inventory 2.6G, osm 2.3G, hazard 1.9G; il DEM duplicato
    `limen/data/dem` è già stato cancellato il 2026-07-21).
  - Nessuno è nel percorso operativo caldo: l'API legge feature pre-calcolate
    dal DB. Servono solo per ri-ingest.
- **Validazioni live rimaste** (bloccate in locale dal Docker instabile, da rifare
  sul server): curl
  `/api/comuni` con `serve`, integration test `tests/integration/test_alert_dispatch_executor.py`.
- **La CI non è mai stata verde** (#90), e questa pagina lo diceva male: il job
  backend veniva **ucciso dal timeout di 30 minuti** a ogni esecuzione da fine
  luglio, non falliva per un errore di I/O dei testcontainers. La causa era una
  suite che seminava le venti regioni (~312.000 celle, ~20 minuti) per test che
  ne valutavano sei. Dalla #90 la CI è divisa in tre job — `backend` (lint,
  tipi, unitari: il gate rapido), `integration` (suite completa con la soglia di
  copertura all'80 %), `slow` (seme nazionale, solo su `main`) — e i test di
  integrazione seminano **una** regione con `run_seed(only=[...])`. Un rosso
  ora è un rosso vero: prima non lo si poteva distinguere da un preesistente.
- **Verdetto shadow ML** (issue #4): finestra di osservazione ~fino a inizio agosto
  2026 prima che la retention 30gg mangi i dati; il challenger ML era
  sistematicamente più basso del champion → probabile "non promuovere".
- **Coastal flood signal**: `coastal_surge_norm` è None per centroidi interni
  (Marine API senza onde); follow-up = campionare un punto costiero.
- **Issue GitHub — 10 aperte, nessuna implementata** (audit del 2026-09-03,
  verificato per grep sul codice, non per titolo; #65 FIRMS chiusa perché
  completa). L'ordine è vincolato dalle dipendenze: **#57** (`hazard_type`,
  registry dei motori, YAML per hazard) sblocca tutto il resto —
  #61→#62→#66→#67/#68 per wildfire, #63→#64 per flood, #58 alla fine. **#59**
  (governance alert: aggregazione comunale, rate limiting, digest) è l'unica che
  può procedere in parallelo, e va chiusa **prima** di abilitare flood in
  produzione. Dettaglio: `gh issue list --repo agent-engineering-studio/limen`.

---

## 3. Comandi essenziali (da `CLAUDE.md`)

```bash
make up / make down          # tutto lo stack (make build per le immagini)
make deploy                  # produzione (../limen-stack) con le immagini GHCR del commit, CI verde
uv sync --all-groups
docker compose -f infra/docker/docker-compose.dev.yml up -d --build   # solo Postgres 16 + PostGIS + pg_cron + pgvector
uv run limen seed            # migrazioni + AOI Puglia/Basilicata + griglia 1 km
uv run limen migrate         # solo migrazioni pendenti
uv run limen partitions      # partizioni giornaliere mancanti + stato tabelle calde
uv run limen seed-municipalities     # confini ISTAT + tag celle (needs GEOSERVER_SOURCE__DB_DSN)
uv run limen bootstrap-static
uv run limen calibrate
uv run limen monitor-once    # LIMEN_MONITOR_AOI / CELL_LIMIT
uv run limen forecast-history
uv run limen report build
uv run limen serve           # :8080  /docs /health /api/...
uv run limen mcp-serve       # MCP limen-ops (LIMEN_MCP_TRANSPORT=stdio|http)
make check                   # ruff check + mypy --strict + pytest + link della doc
( cd frontend && npm install && npm run dev )   # SPA su :5173
( cd frontend && npm run lint && npm test && npm run build )
```

**Gate di qualità prima di ogni commit** (obbligatori, CI li verifica):
`uv run ruff check` **+** `uv run ruff format --check` **+** `uv run mypy` **+**
`uv run pytest`; frontend `npm run lint` + `npm test` + `npm run build`.

---

## 4. Contenuto essenziale delle memorie locali (non si trasferiscono col repo)

- **deploy-target**: VPS self-hosted + Docker, **niente cloud** (no AWS/Azure/GCP).
- **object-store-design**: Protocol con backend `filesystem` + `s3`-compatibile
  (MinIO/R2/B2 via `OBJECT_STORE__ENDPOINT_URL`); niente SDK cloud fuori da
  `data/object_store/`. Azure rimosso.
- **production-stack**: Neon ammesso solo dev/test; in prod Postgres containerizzato.
- **auth-decision**: autenticazione utente **rimossa** (epic #69); mappa
  pubblica, operatività su CLI/MCP. Supera la vecchia `auth-strategy` (Clerk
  abbandonato → auth su DB, fasi A→D
  issue #49 chiusa). Vedi §1.
- **llm-local-ollama**: in locale/container preferire **Ollama** host + qwen; il
  resolver salta i provider cloud senza SDK (fix crash hourly_monitoring). Ordine
  resolver: Anthropic → OpenAI → Foundry → Ollama; una chiave cloud vince su
  Ollama salvo `LLM__PROVIDER`.
- **geoserver-mcp-generic**: `geoserver-mcp` è un MCP GeoServer generico/data-agnostic;
  la semantica ISPRA sta solo nel loader Limen. Distinto da `idrogeo-mcp`.
- **data-layout-plan**: `data/` è theme-first country-agnostic (per ruolo nello
  scoring: `dem/`, `hazard/`, `inventory/`…), mai per nazione; tutti i path via env
  var. Un clone = una nazione. Vedi `data/README.md`.
- **testing-cycle-state**: `calibrate` gira (s_static ok); gate S-vs-ISPRA n/a
  (susceptibility vuota); backtest §2.5 storicamente bloccato (IFFI senza date →
  poi ingest ITALICA). Verificare contro lo stato reale del DB.
- **llamafactory-setup**: fine-tuning LLM = ultima spiaggia (gate B3 superato col
  prompt engineering) — non farlo salvo richiesta.

> Sul nuovo server, quando ha senso, si possono ricreare come memorie di Claude
> partendo da questo elenco.

---

## 5. Invarianti da non violare

Sono in `CLAUDE.md` (tabella "Locked invariants"): Python 3.12 + `uv`; asyncpg +
PostGIS, **no ORM**; migrazioni SQL immutabili; geometrie EPSG:4326 (distanze in
3035); scoring engine **puro** (no DB/rete/LLM); costanti solo in
`hazards/landslide.yaml`; HTTP esterno via `integrations/_http`; degradazione
neutra in lettura; V1 deterministico resta il champion; refresh matview **solo**
via `refresh_mv_latest_risk()`; alert mai inventati + dedup obbligatorio. Leggerli prima di lavorare.

Tre aggiunti il 2026-09-03 (dettaglio in `docs/inference.md`):

- **`quality-local`/`glm52` mai su un percorso sincrono.** Misurato: colibrì ha
  risposto 3 token in 40 s (~0,08 tok/s a freddo). *Ogni* ruolo di
  `LLM__MODELS__*` è sincrono — richiesta HTTP, tool MCP, o un tick dello
  scheduler più breve della risposta. Il caso peggiore non è l'HTTP ma la sweep
  oraria: il loop è sequenziale su tutte le AOI e `_sweep_lock` **scarta** i tick
  successivi, quindi un briefing da decine di minuti ferma il monitoraggio
  nazionale senza un solo errore nei log. Imposto da `SLOW_GENERATION_MODELS` +
  `model_validator` su `LLMSettings`: **il processo rifiuta di partire.**
- **Un solo endpoint di inferenza**: il gateway LiteLLM `:8091`. Routing per nome
  modello, tetto di spesa e fallback locale→cloud vivono lì; una porta diretta li
  aggira. `:8081` è **GeoServer**, non un motore LLM. Dai container l'host è
  `host.docker.internal`, mai `127.0.0.1` (che è il container stesso).
  **Sull'host attuale (12/12/2026: i9 CPU, 16 GB, Docker a 8 GB, niente GPU)
  nessun modello locale gira**: né gateway su `:8091` né llama-swap su `:8083`.
  `lab-agents` chiama direttamente un'API cloud — Claude (`LLM__PROVIDER=anthropic`,
  il predefinito) o OpenAI (`LLM__PROVIDER=openai`), ognuna col suo tetto
  mensile (`LLM__ANTHROPIC_BUDGET_MENSILE_USD`, `LLM__OPENAI_BUDGET_MENSILE_USD`);
  `core`/`api`/`mcp` restano a `LLM__PROVIDER=none`. Il percorso gateway resta
  nel codice. Anche **IRENE è spento** (`LIMEN_IRENE=0`): riservava 7 GB per
  zero chiamate.
- **Porte pubblicate su loopback**: Docker scrive nelle proprie catene iptables
  *prima* di quelle di ufw, quindi il `default deny incoming` dell'host non
  protegge una porta pubblicata. Ogni `ports:` usa una variabile `LIMEN_*_BIND`
  con default `127.0.0.1`; l'esposizione pubblica passa da un reverse proxy su
  443.
