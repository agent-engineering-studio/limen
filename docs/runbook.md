# Runbook operativo

Riferimento per gli operatori dello stack V1 in esecuzione. Da usare
insieme a [`deployment.md`](./deployment.md) per il percorso di
installazione e [`architecture.md`](./architecture.md) per la forma del
sistema.

Copertura **nazionale**: 20 regioni italiane. Avvio completo con
`make up` + `scripts/init_data.sh` (che esegue in sequenza migrate → seed delle 20
regioni → `ingest-events` (truth set e-ITALICA da Zenodo) →
`ingest-events --hazard flood` (perimetri Copernicus EMS) →
`bootstrap-static` → `calibrate`).

## Primo aggiornamento a limen-core (#884)

Il container `limen-worker` è diventato `limen-core`. `make up` e `make deploy`
passano `--remove-orphans` e lo tolgono da soli; se si aggiorna con un
`docker compose up` a mano, o `limen-worker` risulta ancora in `docker ps`,
va tolto: `docker rm -f limen-worker`. Con due scheduler ogni job gira due
volte.

I passi, nell'ordine:

1. La password del ruolo `limen_lab_agents` (`lab-agents` si rifiuta di
   girare come proprietario dello schema), una volta sola, prima del deploy:

   ```bash
   grep -q DB__LAB_AGENTS_PASSWORD .env || echo DB__LAB_AGENTS_PASSWORD=$(openssl rand -hex 24) >> .env
   ```

2. Fermare `lab` e `lab-api` per il primo deploy: seguono main da soli e non
   devono girare mentre `limen-core` applica le migrazioni nuove.

   ```bash
   docker stop limen-lab-updater limen-lab limen-lab-api
   make deploy            # core api lab-agents frontend-static
   docker start limen-lab limen-lab-api limen-lab-updater   # a limen-core sano
   ```

3. Se `limen-worker` resta in `docker ps` (orfano di un `docker compose up` a
   mano): `docker rm -f limen-worker`. Con due scheduler ogni job gira due
   volte.

Dopo un deploy che cambia `infra/docker/lab-updater.sh`, riavviare
l'aggiornatore perché rilegga lo script: `docker restart limen-lab-updater`.
Senza, continua a girare con la versione letta all'avvio (prima di R39
ricreava anche `lab-agents` con il tag del laboratorio).

`lab-agents` gira con il tag di core (`LIMEN_IMAGE_TAG`) e si aggiorna solo con
`make deploy`; `lab-updater` porta all'ultimo main soltanto `lab` e `lab-api`
(R39). Se `limen-lab-agents` riparte ogni cinque minuti con
`lab.attende_migrazioni`, il suo tag è davanti al database: il `.env` o un
`docker compose up` a mano gli hanno dato `LIMEN_LAB_IMAGE_TAG`.

L'API diventa pronta (`/ready`) solo quando il database ha **tutte** le
migrazioni del suo codice: a metà di un deploy aspetta, e dopo cinque minuti
senza `limen-core` esce con un errore invece di aspettare per sempre.

Prima del primo deploy, misurare `EXPLAIN ANALYZE` delle query di
`comune_alerts_repo` (`_OBSERVED_SQL`, `_CELLS_SQL`) su una **copia** del
database di produzione, mai sul database di produzione: girano a ogni sweep
orario.

`limen serve` (l'API da sola, fuori da Docker) non applica più le migrazioni:
su un database nuovo, prima `uv run limen migrate`, oppure avviare
`limen-core`. Senza schema l'API esce con quel messaggio dopo cinque minuti.

### Nota di rilascio: `ALERT__LEVEL=comune`

Il passaggio da `cell` a `comune` **spedisce al primo sweep ogni comune già in
allerta**: la dedup per comune-giorno parte vuota. E le allerte dal livello di
`NOTIFICATIONS__RATE_LIMIT__BYPASS_LEVEL` in su (default `VeryHigh`; se si
abbassa ad `High`, da Alto in su) scavalcano il tetto orario, quindi il governo
del volume non le trattiene. Fare il passaggio in un'ora calma,
non durante un evento.

## Ciclo di una giornata normale

I job periodici girano con APScheduler nel processo **`limen worker`**
(container `core`, `limen-core`, una sola replica), non nell'API: il container `api`
ha `SCHEDULER__ENABLED=false` ed è HTTP puro (#77). `core` è anche il solo
processo che prepara il database: all'avvio applica le migrazioni, imposta le
password dei ruoli ristretti e crea il database di MLflow, prima di registrare
i job; `api`, `lab`, `lab-api` e `mcp` aspettano che sia sano. Lo stack è in
due file inclusi da `docker-compose.demo.yml`: `docker-compose.backend.yml`
(postgres, core, lab, lab-api, lab-updater, mcp, mosquitto) e
`docker-compose.frontend.yml` (api, pg_tileserv, frontend, frontend-static,
proxy). La tabella è quella di
`src/limen/api/jobs/registration.py`; gli orari sono UTC. I job «ogni N»
partono la prima volta dopo un intervallo intero dal boot (lo sweep orario
dopo due minuti), quelli a orario fisso solo all'orario: un riavvio del
worker non li sposta.

| Job | Cosa fa | Quando (env, default) | Condizione |
|---|---|---|---|
| `limen-hourly-monitoring` | Sweep V1 di ogni regione e pericolo: persiste, aggiorna `latest_risk`, manda gli alert. Niente LLM, niente shadow | ogni `SCHEDULER__HOURLY_MONITORING_MINUTES` (60) | `SCHEDULER__ENABLE_HOURLY_MONITORING` (true) |
| `limen-nowcast-monitoring` | Innesco radar DPC: le regioni dove il radar vede pioggia intensa fanno subito lo sweep, senza aspettare l'ora | ogni `NOWCAST__INTERVAL_MINUTES` (15) | `NOWCAST__ENABLED` (true) |
| `limen-firms-monitoring` | Innesco FIRMS: salva i fuochi attivi e fa subito lo sweep delle regioni con abbastanza focolai | ogni `FIRMS__INTERVAL_MINUTES` (45) | solo con `FIRMS_MAP_KEY` |
| `limen-forecast-history` | Previsione per cella a +24/+48/+72 h (celle ≥ Moderato); prima scarica la portata GloFAS EWDS | `SCHEDULER__FORECAST_CELLS_HOURS_UTC` (02/08/14/20) al minuto `SCHEDULER__FORECAST_CELLS_MINUTE` (20) | sempre |
| `limen-forecast-monitoring` | Avvisi di previsione, dopo che la previsione per cella ha rinfrescato `glofas_previsione` | `FORECAST__HOURS_UTC` (02/08/14/20) al minuto `FORECAST__MINUTE` (50), cron e non intervallo dal boot (#489) | `FORECAST__ENABLED` (true) |
| `limen-briefing-enrichment` | Racconto LLM delle regioni salite di classe, in `spiegazioni_regione` | ogni `LLM__BRIEFING_INTERVAL_MINUTES` (10) | sempre (senza candidati è una query) |
| `limen-alert-digest` | Svuota la coda degli alert trattenuti dal rate limit in un messaggio riepilogativo | ogni `NOTIFICATIONS__RATE_LIMIT__DIGEST_INTERVAL_MINUTES` (60) | `NOTIFICATIONS__RATE_LIMIT__ENABLED` (true) |
| `limen-dpc-bollettini` | Bollettino di criticità della Protezione Civile, riscritto solo se cambiato | ogni `SCHEDULER__DPC_BOLLETTINI_MINUTES` (60) | `SCHEDULER__ENABLE_DPC_BOLLETTINI` (true) |
| `limen-ingv-sync` | Terremoti INGV della settimana e scuotimento per cella (componente E delle frane) | ogni `SCHEDULER__INGV_SYNC_MINUTES` (60) | `SCHEDULER__ENABLE_INGV_SYNC` (false) |
| `limen-daily-report` | Report nazionale del mattino sui canali di notifica | alle `REPORT__HOUR_UTC` (06):00 | `REPORT__ENABLED` (true) |
| `limen-html-report` | Report HTML statico | ogni `REPORT__HTML_INTERVAL_HOURS` (1) | `REPORT__HTML_ENABLED` (true) |
| `limen-raccolta-eventi` | Notizie di frane, alluvioni e incendi → estrattore Claude → `verifiche_eventi` (#347) | alle `LLM__EVENTI_ORA_UTC` (06):10 | sempre; senza `LLM__MODELS__EVENTI` lo dice e finisce |
| `limen-fedelta-racconti` | Revisore di fedeltà dei racconti della giornata (Message Batch Claude) | alle `LLM__FEDELTA_ORA_UTC` (21):00 | sempre; senza `LLM__MODELS__FEDELTA` lo dice e finisce |
| `limen-partitions` | Crea le partizioni dei prossimi giorni di `risk_assessments`/`model_runs` e lascia cadere quelle scadute | ogni `SCHEDULER__PARTITIONS_INTERVAL_HOURS` (6) | sempre |
| `limen-nightly` | La notte in un job solo, passi in ordine (sotto) | alle `SCHEDULER__NIGHTLY_HOUR_UTC` (02):00 | sempre |
| `limen-iot-rollup` | Aggregato orario per cella dei sensori in situ | ogni `IOT__ROLLUP_MINUTES` (10) | `ENABLE_INSITU` (false) |
| `limen-iot-partition-rollover` | Partizioni mensili di `sensor_observations` | il 2 del mese alle 02:00 | `ENABLE_INSITU` o `IOT__CITTADINI__ENABLED` |

I passi di `limen-nightly` (`nightly.STEPS`), ognuno con la sua riga in
`job_runs` (`scope=<passo>`); un passo che fallisce non ferma i successivi:
`fwi_pioggia_osservata` (gli ultimi giorni della catena FWI rifatti con la
pioggia DPC osservata), `shadow_ml`, `drift_monitor`, `retrain` (solo se il
drift lo chiede e `TRAINING__AUTO_RETRAIN` è vero), `partitions_maintain`,
`retention` (purga della cache, se `SCHEDULER__CACHE_CLEANUP=apscheduler`;
sotto pg_cron la fa il database), `storage` (peso del database), `backup`,
`egms_release`, `radar_archivio`, `effis_perimetri`, `ems_alluvioni`,
`esposizione_ispra`, `glofas_riferimenti` (portata ordinaria dei nodi
GloFAS, entro `SCHEDULER__GLOFAS_CHIAMATE_PER_NOTTE`).

Fuori dallo scheduler il worker scrive ogni tanto `limen-worker-heartbeat`
in `job_runs` (lo legge `limen worker --health`). Docker fuori da Swarm non
riavvia un container solo *unhealthy*, quindi il worker si sorveglia da sé:
un thread fuori dall'event loop lo fa uscire se il battito non riesce per
`LIMEN_WORKER_WATCHDOG_SECONDS` (900), e `restart: unless-stopped` lo
riavvia (#611; il 13/11/2026 era rimasto fermo sei ore). Nei log l'uscita è
`worker.sentinella.scaduta`.

La sentinella non vede uno stop di **tutta** la macchina: dal 13 al 19/11/2026
Docker è rimasto sospeso cinque giorni e mezzo, e con lui la sentinella. Al
risveglio il worker misura il buco dall'ultimo battito nel database e, oltre
`WORKER__INTERRUZIONE_MINUTI` (30; mai sotto un riavvio da sentinella), scrive `limen-worker-interruzione` in
`job_runs`, logga `worker.interruzione` e manda una mail a
`CONTRIBUTI__DESTINATARI` (#655). Per saperlo *mentre* succede serve
`WORKER__PING_URL`: un monitor «push» (Uptime Kuma, healthchecks) **su un'altra
macchina**, che avvisa quando i ping smettono. Su un Mac va tolta la
sospensione automatica. Gli eventi di un periodo fermo risultano non
verificabili, mai mancati.

Le query del worker hanno 120 s di tetto
(`LIMEN_WORKER_DB_TIMEOUT_SECONDS`), quelle dell'API 30. Non esistono più il sync
settimanale ISPRA IdroGEO (il WFS risponde 401 agli anonimi, vedi «Mancano
dati ISPRA»), né schedule autonomi per pulizia cache, drift o previsione:
reintrodurne uno lo fa girare due volte. Cosa ha girato e quanto è durato:
`uv run limen jobs` (`LIMEN_JOBS_JOB=limen-nightly`, `LIMEN_JOBS_PER_AOI=1`
per le regioni di uno sweep, `LIMEN_JOBS_LIMIT`).

La mappa non ha un refresh da aspettare: `mv_latest_risk` è una vista
normale su `latest_risk` (migrazione 048), che il passo di persistenza
aggiorna con le righe che scrive. Il `PersistResultExecutor` chiama poi
`refresh_mv_latest_risk()`, che oggi rigenera solo il rollup per comune
`mv_comune_risk`, al massimo una volta ogni cinque minuti.

I vettori ISPRA (IFFI, mosaici PAI e idraulico) e i confini dei comuni
stanno nel database di Limen, schema `sorgenti`: `limen geodata-sync` li
scarica, `limen load-vectors` li carica (#426), `limen geoserver-sync` ne
riempie `iffi_landslides` e `pai_hazard` (con `GEOSERVER_SOURCE__DB_DSN`
al database di Limen e `GEOSERVER_SOURCE__SCHEMA_NAME=sorgenti`).
GeoServer è facoltativo: serve solo a chi vuole pubblicare gli strati come
servizio. Il componente H è attivo a partire dal
mosaico di pericolosità idraulica.

## Il decisore AI del laboratorio

Le decisioni del laboratorio (proposte del planner, GO/NO-GO, attivazione dei
parametri) le prende ogni ora il job `limen-lab-decider` di `lab-agents`,
dentro i gate deterministici: un gate fallito è un rifiuto senza modello.
Le versioni di parametri si attivano solo con `LAB__APPLY=true`.

Un esperimento finisce con uno di tre esiti (#978), scritti nel blocco
`evidence` delle metriche (`core/lab_evidence.py`, schema
`limen.lab-evidence` versione 1) e in `esperimenti.decisione`:

| Esito | Significa | Cosa fa |
|---|---|---|
| `GO` | criterio verificato e superato | può autorizzare il passo successivo dentro i gate |
| `NO-GO` | violazione dimostrata di un criterio | si registra senza modello; vince su un criterio non misurabile |
| `INCONCLUSIVE` | evidenza insufficiente, esito non risolto o versione dei dati non accertata | chiude la corsa, non il caso: la prossima misura lo rivaluta; non autorizza niente |

Il decisore scrive `INCONCLUSIVE` da solo, senza modello, quando nessun gate
dice no ma la revisione blocca il GO. Una persona può scriverlo con `limen lab
decide ID INCONCLUSIVE --note …`.

### La verifica di produzione delle frane (`production-check`, #891, #978)

Il cancello dell'epica #712 (≥ 80 % dei comuni con una frana presi entro
72 h, carico ≤ 10 % di comuni-giorno ≥ Moderato a +24 h) si misura così:

- **presi per comune ISTAT**: ogni coppia evento-comune ha il suo anticipo
  sopra lo sfondo, letto sulle sole celle di quel comune; un comune conta una
  volta, ed è *ambiguo* se i suoi eventi discordano. Il report dà la quota
  esatta (senza gli ambigui) e l'intervallo fra «ambigui tutti mancati» e
  «ambigui tutti presi»: se l'80 % ci cade dentro, l'esito è
  `INCONCLUSIVE`. Un evento senza codice ISTAT è *non attribuibile* e resta
  fuori, elencato;
- **carico per orizzonte** (+24, +48, +72 h e l'unione), con numeratore,
  denominatore e giorni: il cancello legge solo +24 h, gli altri si mostrano;
- **finestre con nome** (`config/lab_checks.yaml`, `LIMEN_PRODUCTION_CHECK_WINDOW`):
  `official_712` (27/11 14:00 – 11/12 14:00 UTC) e `short_891` (5/12 00:00 –
  11/12 14:00 UTC) non sono la stessa misura, e il report dice quale ha letto;
- **la corsa guasta del 4/12 08:20 UTC** (`faulty_runs`) esce dal carico, e il
  report confronta le stesse date con e senza; se il carico sta entro
  `near_margin` dal tetto, mostra a parte i 13 giorni civili interi
  28/11-10/12. Il 39,6 % del rollout non è un riferimento per la v1.1;
- **`ALERT__LEVEL`**: un confronto osservato all'orizzonte zero, dal primo
  giorno intero dopo il primo sweep valido da `alert_level_start`, su tre
  giorni misurati, con le notifiche stimate del primo giro. È solo una
  raccomandazione: il cambio resta nel `.env` di produzione.

```bash
docker exec limen-lab limen lab add "#712 ufficiale" --command production-check \
  -p LIMEN_PRODUCTION_CHECK_WINDOW=official_712
```

```bash
# Le decisioni, con il perché, il gate e l'esito (confirmed / reverted / pending)
docker exec limen-lab-agents limen lab decisions --limit 20
# Le stesse in JSON, come GET /api/lab/ai-decisions
docker exec limen-lab-agents limen lab decisions --json
```

Per scavalcarlo si usano i comandi di sempre (`limen lab decide`, `lab
proposals reject`, `lab params rollback`): il decisore lavora solo su ciò che
è ancora in attesa, e una decisione di una persona non la sovrascrive mai
(un GO/NO-GO diverso dal suo diventa l'esito `reverted` della sua). `limen
lab pause` ferma anche lui, prima del soggetto successivo. Un `hold` vuol
dire «poco sicuro»: il soggetto torna al modello dopo `hold_cooldown_hours`.
Tetti, confidenza minima, raffreddamento e finestre di conferma stanno in
`config/lab_decider.yaml`; il tetto giornaliero delle proposte è quello del
planner (`max_enqueued_per_day`), uno per tutti e due; senza
`LLM__MODELS__DECIDER` il ruolo usa il modello di default del gateway.

## GloFAS v5: il controllo della forma e della versione (#808, #978)

`limen glofas-canary` fa una richiesta piccola all'EWDS, una alla volta,
sull'account condiviso con la produzione. Risponde a due domande distinte:

- **compatibilità della richiesta**: la richiesta è accettata, il file si
  legge con il lettore della produzione e ci sono valori finiti a ogni
  anticipo atteso;
- **versione dei dati**: l'emissione scritta nel file è quella chiesta, e
  ci sono i segni di `canary.version_markers` (`config/glofas_skill.yaml`).

| Esito | Quando |
|---|---|
| `GO` | tutti i criteri verificati; con `v5` è `v5_proven` |
| `NO-GO` | richiesta rifiutata, file illeggibile (non per la ri-previsione v5), anticipo mancante, valori non finiti su una corsa che ne ha, file che dichiara un'altra versione |
| `INCONCLUSIVE` | coda piena, chiave o licenza non accettata, errore del servizio, corsa non pubblicata o antecedente il 10/12, nessun valore nella cella, picco nullo, emissione diversa, versione non accertata |

Un `INCONCLUSIVE` si riprova alla corsa successiva del programma, mai subito.
Previsione (`forecast`), ri-previsione (`reforecast`) e storico
(`historical`) si provano a parte (`LIMEN_GLOFAS_CANARY_DATASET`).

**Ri-previsione v5 (#1044).** Il controllo cerca nel catalogo pubblico l'ultima
corsa di riferimento dal 13/12/2026 in poi e la chiede con la data storica più
recente. Se non c'è, nessuna richiesta e `INCONCLUSIVE`: mai v4, una corsa
pre-rilascio o un'altra data. Finché nessun file v5 vero è stato letto, un file
che il lettore non legge è `INCONCLUSIVE`, perché il difetto può essere nostro.
File, ora di arrivo e prova (`reforecast_v5_proof.json`) stanno in
`reforecast-skill/version_5_0/canary/`, nella cartella dei dati GloFAS. La
stessa corsa si rilegge dal disco senza una nuova richiesta e senza rinnovare
la prova, che scade dopo `canary.proof_max_age_days`. Un file nuovo sostituisce
sempre la prova, anche quando non prova niente; una coda piena no. `glofas-skill`
non scarica senza una prova `GO` valida, e per ora neanche con: le soglie di
piena del protocollo sono quelle v4.

I segni di versione (`v5` per la previsione, `v5-reforecast` per la
ri-previsione) sono vuoti finché non si legge un vero file v5. Il primo
report della prova v5 elenca gli attributi del file (`file.attributes`); da
lì si scelgono i segni e li si scrive nello YAML con una PR. Finché quella PR
non c'è, la prova v5 resta `INCONCLUSIVE` anche se la richiesta passa: è
giusto così, perché una richiesta accettata non prova la versione dei dati.

I frammenti della skill (`glofas-skill`) hanno una cartella per versione dei
dati e un `provenance.json` per frammento. Quelli scritti prima di #978 sono
v4, senza provenienza. Una skill su frammenti di versioni diverse è
`inconclusive`.

## La dashboard del laboratorio (`#/lab`)

La pagina `#/lab` è la vista del laboratorio e dell'AI, a tutta pagina come la
mappa; `#/laboratorio` ci rimanda, e le schede di dettaglio restano su
`#/laboratorio/esperimenti|stato|storia|benchmark`. È **in sola lettura**: non
ha token né pulsanti, non chiama modelli. Le decisioni le prende l'AI (e
restano dei comandi `limen lab …` e degli strumenti MCP di `limen-lab` dietro
`LAB__ADMIN_TOKEN`).

Legge le GET di `limen.lab_api.rest`, che servono sia `api` (la SPA, via
`/api/`) sia `lab-api`: `ai-jobs`, `ai-usage`, `ai-activity`, `overview`,
`territory`, `champion`, `timeline`, `planner-sessions`, `campaigns`, più
`ai-decisions` del decisore. Gli orari dei job AI vengono da
`limen.lab_agents.schedule`, lo stesso modulo con cui `lab-agents` li registra
(in UTC). Del tetto `LLM__ANTHROPIC_BUDGET_MENSILE_USD` esce solo la quota in
percento; errori e motivi passano da un filtro che toglie ogni importo. Le
soglie della maturità per regione sono in `config/lab_maturity.yaml`. Lo
sfidante legge tag e metriche del run MLflow (`SCORING__MLFLOW_TRACKING_URI`):
un registro che non risponde dà «non misurato», non un errore.

## Sonde di salute

* **Liveness** — `GET /health` restituisce 200 con i booleani `pool` e
  `cache`. L'orchestratore dei container dovrebbe riavviare dopo 5+
  fallimenti consecutivi.
* **Readiness** — `GET /ready` restituisce 503 finché il lifespan non ha
  completato il bootstrap. Da usare come health check del load
  balancer; l'`HEALTHCHECK` di `infra/docker/Dockerfile.api` punta già
  a questo endpoint.

## Comandi operativi comuni

```bash
# Workflow one-shot per un'AOI: calcola e salva i punteggi, non spedisce allerte
LIMEN_MONITOR_AOI=it-puglia uv run limen monitor-once

# Ricalcola s_static + stat di normalizzazione per-AOI, esegue il gate §2.5 S↔ISPRA
uv run limen calibrate

# Ingest del truth set e-ITALICA (eventi da Zenodo) usato dal backtest
uv run limen ingest-events

# Replay di una qualsiasi finestra — scrive reports/backtest_<aoi>_<start>_<end>.md
# (pioggia CERRA + truth set e-ITALICA)
LIMEN_BACKTEST_AOI=it-puglia \
LIMEN_BACKTEST_START=2018-10-28T00:00:00+00:00 \
LIMEN_BACKTEST_END=2018-11-02T00:00:00+00:00 \
  uv run limen backtest

# Lo stesso giro dentro il container della demo (nemmeno questo spedisce allerte)
docker compose -f infra/docker/docker-compose.demo.yml exec api \
  python -c "import asyncio; from limen.cli.monitor_once import run; asyncio.run(run())"
```

## Backup

PostGIS custodisce la source of truth. L'ObjectStore contiene solo i
byte dei raster referenziati da `raster_refs` — il DB ha i checksum,
quindi un re-pull è verificabile.

### Backup notturno automatico (#304)

Lo fa il passo `backup` del notturno (`limen-nightly`, riga `job_runs` con
`scope=backup`), sul bucket `BACKUP__*`, fuori dal server: schema di tutto,
dati dello stato (~2 GB su 31), ruoli senza password, cartelle di
`BACKUP__CARTELLE`, manifest con sha256. Retention `BACKUP__RETENTION_GIORNI`,
tenendo sempre gli ultimi `BACKUP__TIENI_ALMENO`. Dettagli e procedura da
zero: `docs/manual.md`, «Backup and restore».

Controlli:

```bash
uv run limen jobs                 # la riga `limen-nightly / backup`
docker exec limen-core limen backup list   # i backup completi sul bucket
```

Se nei log compare `integration.degraded label=backup.stale`, l'ultimo backup
riuscito ha più di `BACKUP__ETA_MASSIMA_ORE` ore: guardare l'errore della riga
`backup` in `limen jobs` (credenziali del bucket, spazio, `pg_dump`).

### Backup a mano

```bash
docker exec limen-core limen backup        # da limen-core, come il notturno
```

Dall'host, dove `pg_dump` non c'è, i comandi passano dal container del
database: `BACKUP__COMANDO_PG="docker exec -i limen-postgres"` e
`BACKUP__DSN=postgresql://limen:limen@localhost:5432/limen`, poi
`uv run limen backup`.

### Restore

```bash
scripts/stack.sh compose stop api core mcp pg_tileserv
scripts/stack.sh compose run --rm --no-deps core limen restore --confirm   # l'ultimo backup completo
scripts/stack.sh compose run --rm --no-deps core limen restore --confirm --key backup/2026-10-24T02-05-00Z/
```

Prima si fermano API, core, MCP e pg_tileserv: il ripristino si
rifiuta se altri client sono connessi, o se il database è a una migrazione
diversa da quella del backup (`--force` per farlo comunque). Sovrascrive il
database (`pg_restore --clean --if-exists`): prima i ruoli, poi le tabelle,
poi riconta le righe di ogni tabella salvata contro il manifest, e se non
tornano esce con 1. Poi dimentica in `dataset_versions` le versioni degli
strati vuoti, crea le partizioni dei prossimi giorni e fa
`refresh_mv_latest_risk()`. Rilanciarlo è innocuo. Misurato sui dati di
produzione il 2026-10-24: backup di 202 MB in 41 s, ripristino verificato in
62 s. Le tabelle di
`BACKUP__SOLO_SCHEMA` tornano vuote: le riempiono lo sweep orario
(`latest_risk`, `risk_assessments`), `scripts/load_static_data.sh` / `limen
geoserver-sync` (strati ISPRA) e `scripts/osm_data.sh`.

### Training a parte

I comandi di «Backup e ripristino del training ML» (sotto) restano per
spostare solo il dataset di addestramento e MLflow.

### ObjectStore

* Backend `filesystem`: niente cron (#306). Il volume è montato nel worker
  in `/var/lib/limen/objects`, quindi lo porta via il backup notturno:
  `BACKUP__CARTELLE=/var/lib/limen/mlruns,/var/lib/limen/objects` nel `.env`
  (vedi «Backup e ripristino»).
* Backend `s3`-compatibile: usare le primitive di
  snapshot/replicazione del fornitore (R2, B2, MinIO espongono tutti
  regole di lifecycle).

## Playbook per gli incidenti

### "Tutti i run di monitoraggio sono vuoti"

1. Controllare `GET /ready` e `/health`. Se 503, controllare i log di
   `limen-core` (`scripts/stack.sh compose logs -f core`) per fallimenti delle migrazioni: l'API
   non migra, aspetta lo schema.
2. Verificare che la griglia dell'AOI esista: `SELECT COUNT(*) FROM grid_cells WHERE aoi_id = 'it-puglia';`
3. Verificare che `cell_static_factors` abbia righe: stessa query su
   `cell_static_factors`. Se 0, eseguire `uv run limen bootstrap-static`.
4. Controllare la raggiungibilità di Open-Meteo — il
   `MeteoFetchExecutor` degrada silenziosamente a `None` su un 5xx ma
   logga `integration.degraded`.

### "Alluvione e incendio danno zero su ogni cella"

Zero esatto ovunque, con `computed_at` recente, non è un territorio calmo:
è l'assenza di dato che arriva fino in fondo. Il breakdown lo dice —
`fire_weather: null` con `spinup: true`, `rain_mm: null`,
`discharge_ratio: null` — e i motori degradano come devono.

1. Contare i degradi dell'ultima giornata:
   `docker logs limen-core --since 24h | grep -c integration.degraded`.
   Un numero a tre cifre tutto su etichette `openmeteo.*` è il tetto
   giornaliero dell'API pubblica, non un guasto di rete.
2. Confermarlo con una chiamata a mano: la risposta è
   `{"error":true,"reason":"Daily API request limit exceeded..."}`, non un
   timeout.
3. Guardare i nodi FWI: `SELECT day, count(*) FROM fwi_state GROUP BY day
   ORDER BY day DESC LIMIT 8;`. Se il conteggio cala di giorno in giorno,
   la catena si sta spegnendo dal nord — è il fronte del quota che si
   ritira, non una perdita di stato.
4. La cura è l'istanza propria: l'istanza parte con `make up`, poi
   `scripts/weather_profile.sh autonomous` (sezione «Profilo meteo» qui sotto, #142/#862).

### "L'istanza meteo risponde 200, ma il dato non c'è" — il canary

Un'istanza Open-Meteo che non ha un modello o una variabile non dà errore:
risponde 200 con la serie tutta `null`. L'healthcheck del container non lo
vede, e il vecchio `meteo-check` (solo `/v1/forecast`, senza `models`)
nemmeno: il 7/12/2026 `cerra` dava 0/48 valori e passava (audit
[#852](misure/weather-autonomy-audit.md)).

`scripts/openmeteo_sync.sh --check` esegue `limen weather-check --base-url
http://127.0.0.1:8085` (`OPENMETEO_BASE_URL` per un altro indirizzo). Per
ogni consumatore chiede **le sue variabili con i suoi modelli** e conta i
valori non nulli di ogni serie:

| Sonda | Consumatore | Endpoint e modelli |
|---|---|---|
| `sweep` (indispensabile) | sweep orario e previsioni: pioggia, suolo, neve, meteo FWI | `/v1/forecast`, `OPENMETEO__MODELS` |
| `rain-models` | scheda cella «Come nasce» | `/v1/forecast`, i cinque modelli di `previous_runs.MODELLI`; una serie con un solo `null` è scartata e conta come vuota |
| `api-30` | pioggia antecedente API_30 | `/v1/archive`, `OPENMETEO__MODELS`, ultimi 30 giorni |
| `archive-era5` | backtest, climatologie, `fwi-backfill` | `/v1/archive`, `era5`, Genova 23–24/11/2019 |
| `archive-cerra` | `limen train`, feature di pioggia | `/v1/archive`, `cerra` |
| `glofas` | portata (H della frana, ramo fluviale) | `/v1/flood` |
| `marine` | onde (H della frana) | `/v1/marine` |

Esce con **1** se una serie è vuota (o bucata, per `rain-models`) o una
richiesta fallisce, anche se il consumatore è facoltativo: un consumatore
che riceve zero valori senza errore è proprio il guasto da fermare. Ogni
riga dice se il dato è indispensabile al punteggio. Senza `--base-url`
(`uv run limen weather-check` o dal container) sonda gli URL che il codice
usa davvero: quelli di `OPENMETEO__PROFILE`, o, senza profilo,
`OPENMETEO__*_URL` (l'API pubblica se vuote). In testa stampa il profilo.

Che cosa fare quando fallisce:

- `sweep` vuota: il sincronizzatore del modello in `OPENMETEO__MODELS` non
  gira (`scripts/stack.sh compose logs -f openmeteo`, `docker ps | grep openmeteo-sync`), o il modello
  nominato non è fra quelli sincronizzati. È l'unica che spegne il punteggio.
- `archive-*` vuota: l'istanza non ha quel modello d'archivio. `era5` si
  sincronizza con `./scripts/openmeteo_sync.sh --archive` (gigabyte: va
  deciso, non lanciato a mano); `cerra` sul bucket non c'è (#856).
- `rain-models` incompleta: il modello sparisce dalla scheda della cella
  (#859 / #861).
- `glofas`/`marine` vuote: l'istanza non legge il bucket. Con
  `OPENMETEO__FLOOD_URL` / `__MARINE_URL` vuote il codice usa l'API pubblica
  e queste sonde la interrogano (#858).

L'immagine dell'istanza è scritta una volta sola, in
`infra/docker/docker-compose.meteo.yml` (`x-openmeteo-image`); lo script di
sync la legge da lì e `OPENMETEO_IMAGE` la sostituisce in tutti e due.
Rollback di un aggiornamento d'immagine: rimettere la versione precedente
in quella riga, `make up`, `scripts/openmeteo_sync.sh --check`.

### Profilo meteo: istanza propria o API pubblica (#862)

Un interruttore solo, `OPENMETEO__PROFILE` nel `.env`, decide da dove
arrivano i quattro endpoint che l'istanza propria sa servire:

| Endpoint | `autonomous` | `public` |
|---|---|---|
| previsione `/v1/forecast` | istanza (`OPENMETEO__INSTANCE_URL`, vuota ⇒ `http://openmeteo:8080`) | API pubblica |
| archivio `/v1/archive` (era5) | istanza | API pubblica |
| portata `/v1/flood` (GloFAS) | istanza (dal bucket) | API pubblica |
| onde `/v1/marine` | istanza (dal bucket) | API pubblica |
| corse passate (`previous-runs`) | **sempre API pubblica**: l'istanza risponde 200 con `precipitation_previous_dayN` tutto `null` | API pubblica |
| previsioni storiche (`historical-forecast`) | **sempre API pubblica**, stessa riserva; l'archivio proprio è `limen weather-archive` | API pubblica |

Il profilo **vince** sugli `OPENMETEO__*_URL` singoli: non esiste uno stato
con la previsione sull'istanza e l'archivio sull'API pubblica perché è
rimasta una riga. Gli URL singoli rimasti nel `.env` sono ignorati e
`docker exec limen-core limen weather-profile status` li elenca. Con `OPENMETEO__PROFILE` vuoto vale il
comportamento di prima, URL per URL; se puntano in parte all'istanza e in
parte no il profilo si legge `mixed`. Con `autonomous` e `OPENMETEO__MODELS`
vuoto si nomina `ecmwf_ifs025`, l'unico modello sincronizzato che porta
tutte le variabili (`dwd_icon_eu` si è fermato sul bucket il 30/11/2026).
Il profilo lo dicono `limen weather-check` (in testa), `GET
/api/weather/status` (`profile`, `public_only`) e la pagina di installazione
(«Open-Meteo locale/pubblica»). La pagina non lo cambia: il container non
può riscrivere il `.env` dell'host né ricreare se stesso.

**Passare all'istanza propria** (dall'host, nella cartella del repository):

1. `make up` — avvia anche l'istanza e i sincronizzatori (~11 GB di disco,
   0,6 GB di RAM misurati il 7/12/2026); da soli:
   `scripts/stack.sh compose up -d --no-deps openmeteo openmeteo-sync-ifs openmeteo-sync-icon`.
2. `scripts/weather_profile.sh autonomous` — esegue `limen weather-profile check`: il
   canary nel container del worker (sull'istanza come la vedranno i
   consumatori), o dall'host con `uv` su `127.0.0.1:8085` se il worker non
   gira. Decidono cinque sonde: `sweep`, `api-30`, `archive-era5`, `glofas`,
   `marine`. `rain-models` e `archive-cerra` si stampano ma non bloccano
   (modelli del confronto non sincronizzati, #859/#861; CERRA non è sul
   bucket, #856). Se una delle cinque è vuota o fallisce il comando
   **rifiuta**, esce con 1 e non scrive niente: il meteo resta dov'era.
   Se passano tutte scrive `OPENMETEO__PROFILE=autonomous` e ricrea `api`
   e `core` (`docker compose up -d --no-deps api core`). `mcp` e i
   container del laboratorio prendono il profilo al prossimo `make up`.
3. `docker exec limen-core limen weather-profile status` e
   `scripts/openmeteo_sync.sh --check` — il primo chiede al worker
   il profilo che sta usando, il secondo che ogni consumatore riceva dati.

**Rollback all'API pubblica:** `scripts/weather_profile.sh public`. Scrive
`OPENMETEO__PROFILE=public` e ricrea `api` e `core`, **senza** canary:
tornare indietro non deve dipendere dall'istanza che si sta lasciando.
Rieseguito non cambia il file (idempotente). L'API pubblica è solo non
commerciale e ha un tetto di 10.000 chiamate al giorno, che gli sweep di
tutta Italia superano in un tick: è un ripiego per un guasto dell'istanza,
non uno stato in cui restare. Si torna con `scripts/weather_profile.sh autonomous`. Il
profilo non commuta mai da solo (ADR 0001, punto 4): un'istanza che smette
di rispondere fa degradare a «non misurato», non manda in silenzio
sull'API pubblica.

`scripts/weather_profile.sh` è l'unico che
scrive `OPENMETEO__PROFILE`: riscrive il `.env` sul posto (tiene i permessi
0600), lascia le righe commentate, riduce a una le righe attive doppie.
`WEATHER_RECREATE=0` scrive senza ricreare i container.

**Installazione nuova:** `./scripts/installa.sh --meteo autonomous` (o la
risposta alla domanda, se interattivo) fa avviare l'istanza a
`nuovo_host.sh` e poi esegue `scripts/weather_profile.sh autonomous`, con il canary. Se
il canary non passa l'installazione prosegue sull'API pubblica e lo dice;
si riprova con `scripts/weather_profile.sh autonomous`. Senza scelta resta l'API
pubblica. Un `.env` con un profilo o con gli URL singoli di prima non si
tocca.

**Dismissione dell'istanza** (niente si cancella da solo):

1. `scripts/weather_profile.sh public` — prima il rollback, così nessun consumatore
   chiama più l'istanza.
2. `scripts/stack.sh compose rm -sf openmeteo openmeteo-sync-ifs openmeteo-sync-icon`
   — ferma istanza e sincronizzatori (il profilo `meteo` resta acceso: il
   prossimo `make up` li riavvia). Il volume
   `limen-openmeteo-data` resta, con i modelli sincronizzati e la cache.
3. Controllare: `docker exec limen-core limen weather-profile status` deve dire `public`, e
   `docker ps | grep openmeteo` non deve restituire niente.
4. Recuperare il disco **solo se si è sicuri di non tornare indietro**:
   `docker volume inspect limen-openmeteo-data` per il percorso,
   `docker system df -v | grep openmeteo` per la dimensione, poi
   `docker volume rm limen-openmeteo-data`. È irreversibile: rifare il volume
   vuol dire risincronizzare (la previsione in minuti, un archivio era5 in
   ore e gigabyte). L'archivio delle corse (`$DATA_ROOT/archivio/meteo-corse`)
   è fuori dal volume e non si tocca.
5. Il compito `archive` del lotto meteo notturno (`weather_batch`) si salta da
   solo con la previsione sull'API pubblica: non c'è da spegnerlo. Il canary
   e la potatura continuano a girare.

### "pg_tileserv risponde 404 su una vista appena creata"

Il catalogo di pg_tileserv si legge all'avvio. Una migrazione che crea una
vista, una funzione di tile o una colonna nuova non la rende visibile finché il
container non riparte (`scripts/deploy.sh` e `scripts/mac.sh avvia` lo
fanno da soli): `docker compose -p limen restart pg_tileserv`. Un 404 su una
vista che esiste in Postgres è quasi sempre questo, non un errore di nome.

L'altra causa è il ruolo. pg_tileserv si collega come `limen_tiles`
(migrazione 078, #269), che legge solo i layer della mappa: una vista nuova
va concessa in una migrazione (`GRANT SELECT ON … TO limen_tiles`, o
`SECURITY DEFINER` per una funzione) e aggiunta a `PUBBLICATI` in
`tests/integration/test_ruolo_tiles.py`. Una migrazione che ridefinisce
`risk_at`, `multi_hazard_at` o `forecast_at` ripete `SECURITY DEFINER SET
search_path = public, pg_temp` (`CREATE OR REPLACE` la riporta INVOKER), e una
che ricrea una vista concessa ripete il `GRANT`. Mai collegarlo di nuovo come
`limen`: pubblicherebbe ogni tabella con una geometria, `sensor_devices`
compresa.

### "pg_tileserv non parte" / la mappa è vuota dopo un aggiornamento

La password di `limen_tiles` sta nel `.env` come `DB__TILES_PASSWORD`
(esadecimale, `openssl rand -hex 24`: finisce dentro un URL) e la imposta
`limen-core` all'avvio, così come `uv run limen migrate`. Senza, `core` scrive
`migrate.ruolo_senza_password` (con `ruolo=limen_tiles`) e pg_tileserv riparte in loop perché non
entra. Dopo averla messa: `make up`, poi
`curl -s http://127.0.0.1:7800/index.json | jq 'keys'` deve elencare dodici
layer e nessuna tabella grezza.

### "Gli alert non partono"

1. Verificare che almeno una cella superi `ALERT__MIN_LEVEL`. La
   `GET /api/aoi/{id}/risk/latest` (Phase 5) mostra le ultime classi.
2. Controllare `alert_dispatches` per righe recenti di quella cella: se
   una riga rientra nella finestra di dedup, l'executor ha soppresso la
   ripetizione by design. Regolare `ALERT__DEDUP_WINDOW_MINUTES` se
   necessario.
3. Verificare che i canali siano elencati in
   `NOTIFICATIONS__ENABLED_CHANNELS` E che le credenziali di ciascun
   canale siano impostate. Un canale non configurato restituisce
   silenziosamente `False` — nessun errore, nessun alert.
4. Ispezionare i log per `notifications.channel.error` (un canale ha
   sollevato un'eccezione) o `notifications.dispatch.empty` (nessun
   canale configurato).
5. `alert_dispatch.all_channels_failed`, `job.alert_digest.all_channels_failed`
   e `job.forecast.all_channels_failed` dicono che nessun canale ha
   consegnato: l'avviso non risulta spedito e riparte al giro dopo.
6. Uno sweep a mano (`limen monitor-once`, `tool_run_monitor`) non spedisce
   e non registra allerte: `alert_dispatch.skip` con `reason=no dispatcher`.
   Le spedisce lo sweep orario di `limen-core`.

### "Mancano dati ISPRA (IFFI, PAI, mosaico idraulico)"

1. Non c'è più un sync settimanale: il WFS di IdroGEO risponde 401 a un
   utente anonimo. I dati arrivano dai download open data, che
   `limen geodata-sync` scarica in `GEOSERVER_SHAPEFILE_DIR` (passo 3/7 di
   `scripts/load_static_data.sh`, anche da `scripts/init_data.sh`).
2. `limen load-vectors` li carica nel database di Limen, schema
   `sorgenti` (#426), e `limen geoserver-sync` ne riempie `iffi_landslides` e
   `pai_hazard`. Salta gli shapefile non cambiati: per ricaricarli,
   `LIMEN_VECTORS_FORCE=1` o `--force`. GeoServer non serve; chi lo tiene per
   pubblicare gli strati li ricarica nel suo PostGIS con
   `GEO_INIT_FORCE=true scripts/stack.sh compose --profile geoserver run --rm geoserver-init`.
3. Un file che non è arrivato lo dice il log `geodati.file_fallito` (o
   `geodati.base_fallito`); il giro dopo lo riprova.
4. Una tabella attesa che manca in `sorgenti` (#665) non ferma
   `geoserver-sync`, ma lo dicono il log `geoserver_source.tabelle_mancanti`,
   la riga `geoserver` / `tabelle_mancanti:<aoi>` di `dataset_versions` e il
   riepilogo `limen data-quality`. Con `--strict`
   (`LIMEN_GEOSERVER_SYNC_STRICT=1`) il comando esce con 1. Una tabella
   vuota invece è normale: per un layer che IdroGEO non ha, ispra-idrogeo
   scarica un file vuoto.

### "La mappa è vuota"

1. Verificare che pg_tileserv raggiunga le viste delle tile:
   `curl http://pg_tileserv:7800/index.json | jq '.[] | .name'`.
2. `mv_latest_risk` è una vista normale (migrazione 048): ha una riga per
   cella e pericolo anche senza punteggi. Quello che conta è `latest_risk`:
   `SELECT hazard_type, COUNT(*) FROM latest_risk l JOIN grid_cells g ON
   g.id = l.cell_id WHERE g.aoi_id = 'it-puglia' GROUP BY 1;`.
3. Se 0, non c'è niente da rinfrescare: manca lo sweep. Guardare
   `uv run limen jobs` (`LIMEN_JOBS_JOB=limen-hourly-monitoring`) e il
   worker, o innescare un ciclo con `limen monitor-once`.
   `SELECT refresh_mv_latest_risk();` rigenera solo il rollup per comune.
4. Verificare che `API__PG_TILESERV_URL` sia impostata nell'env del
   container API.

### "Il lifespan di FastAPI non parte"

Il lifespan va in crash su:

* DB irraggiungibile → controllare `DB__CONNECTION_STRING` +
  l'healthcheck del container `postgres`.
* Migrazione errata → checksum mismatch su un file già applicato. **Non
  modificare le migrazioni applicate** — aggiungerne una nuova.
* Fallimento del resolver LLM → impostare `LLM__PROVIDER` esplicitamente
  o rimuovere l'override così che la precedenza ricada su Ollama. In
  prod si usa un host Ollama con modello qwen; il resolver ricade su
  Ollama se manca l'SDK del provider cloud.

## Richieste al servizio radar del DPC

Il servizio `radar-api.protezionecivile.it` non ha condizioni d'uso scritte né
un limite di richieste dichiarato (#627). Finché il Dipartimento non ne indica
uno, Limen si dà questo tetto: **meno di 1.000 richieste al giorno** a regime
per un'installazione con 20 aree monitorate, più il primo recupero
dell'archivio, di notte, entro `RADAR_ARCHIVE__FILE_PER_NOTTE` (1.500).

Il conto, dalla configurazione predefinita:

| per che cosa | ogni quanto | richieste al servizio | file |
|---|---|---|---|
| sveglia (SRI) | 15 minuti (`NOWCAST__INTERVAL_MINUTES`) | 192 | 96 |
| pioggia caduta (CUM) | giro orario, per ogni area | 528 | 48 |
| catena degli incendi (CUM24) | una volta a notte | 2 | 2 |
| archivio (CUM3 e SRT1) | una volta a notte | 32 | 32 |
| **totale** | | **754** | **178** |

Un fotogramma costa due richieste al servizio (qual è l'ultimo, e il link) e
un file scaricato dal link; la pioggia caduta chiede qual è l'ultimo per ogni
area e scarica solo i fotogrammi nuovi. I bollettini non passano da questo
servizio: si leggono da GitHub.

`limen measure-radar` rifà il conto con la configurazione in uso
(`LIMEN_RADAR_AREAS` per il numero di aree) e lo scrive nel report. Prima di
abbassare l'intervallo della sveglia o del giro orario, o di aggiungere aree
oltre le 20, rifare il conto: se supera il tetto, la scelta va scritta qui.
I file scaricati si contano nei log (`dpc.radar.fetched`, `dpc.archivio.done`).

Dalla dpc-radar 0.4.0 (#674) la mappa di affidabilità non conta più i
pluviometri guasti del «Merging»: 8.056 km² diventano affidabili (≥ 0,5) e
2.054 smettono di esserlo (Foggia da 0,18 a 0,93). I report `misura_radar_*`
archiviati in `docs/misure` fino al 19/11/2026 sono fatti con la mappa della
0.3.0: prima di accendere `pluvial.observed.blind` la misura di adozione va
rifatta.

Con dpc-radar 0.3.0 (#643) la sveglia legge gli SRI dell'ultima mezz'ora (t,
t − 15, t − 30) per il moto dei temporali; i due più vecchi sono quelli dei
giri prima, tenuti in memoria (gli ultimi dodici SRI), e l'ultimo si riscarica
solo se il DPC ne ha pubblicato uno nuovo: a regime il conto non cambia. Il
nowcast dell'alluvione, quando sarà acceso, legge la stessa serie, tenuta
quattro minuti per tutte le regioni dello sweep. Fuori dal conto, perché
a domanda: gli strumenti radar del server MCP (`tool_radar_*`, con i
fotogrammi in memoria), `limen radar-event-report` (33 richieste per evento,
nessuna se l'archivio ha quel giorno) e la misura una tantum
`LIMEN_RADAR_MEASURES=adozione limen measure-radar` (circa 300 richieste).
`LIMEN_RADAR_MEASURES=rarita limen measure-radar` non chiede niente al DPC: legge
dal database lo sweep orario dell'alluvione e dice quanti comuni-giorno, e
quanti eventi verificati, stavano a ≥ Moderato solo grazie alla rarità
(forchetta fra suolo asciutto e saturo). Il carico previsionale di
`limen verifications-report` la rarità non lo tocca: la previsione per cella non
porta la pioggia osservata.

## Osservabilità

Avviare lo stack Grafana LGTM accanto alla demo:

```bash
docker compose \
  -f infra/docker/docker-compose.demo.yml \
  -f infra/docker/docker-compose.observability.yml \
  up -d --build
```

Poi puntare l'API su di esso:

```env
API__OTEL_OTLP_ENDPOINT=http://observability:4318
API__OTEL_SERVICE_NAME=limen-api
```

UI Grafana → `http://localhost:3000` (Viewer anonimo). Le dashboard
provisionate:

* **Limen — risk metrics (§3.9)** — i cinque strumenti custom OTel.
* **Limen — system health** — pool DB, tassi di richiesta, run dei job,
  volume di alert, log recenti.

## Versioni + provenienza

* La versione del motore di scoring attivo è in
  `RegionalThresholds.model_version` (default `limen-deterministic-v1`).
  Ogni `risk_assessments.pipeline_version` persistito la referenzia.
* I dataset esterni sono etichettati da
  `dataset_versions(source, dataset, version)`.
* Le licenze open-data e l'attribuzione di Open-Meteo / ISPRA / INGV /
  EFFIS sono documentate nella sezione «Licences and attribution» di `docs/manual.md` —
  propagarle a qualsiasi rendering pubblico.

## Deploy

VPS self-hosted + Docker. Nessun cloud provider (no AWS/Azure/GCP).
L'object storage per i backup è S3-compatibile (R2, B2, MinIO).

## Backup e ripristino del training ML

Il dataset di training (37k+ campioni con pioggia CERRA, ~13 h di replay) e
il modello addestrato (registro MLflow) sono artefatti costosi che NON stanno
in git. Prima di migrare macchina o dopo un retrain riuscito:

```bash
mkdir -p data/backups
docker exec limen-postgres pg_dump -U limen -d limen -t training_samples --data-only -Fc \
  > data/backups/training_samples_$(date +%F).dump
tar czf data/backups/mlflow_$(date +%F).tgz mlflow.db mlruns
```

Sulla macchina nuova (dopo `scripts/init_data.sh`):

```bash
docker exec limen-postgres psql -U limen -d limen -c "TRUNCATE training_samples;"
docker exec -i limen-postgres pg_restore -U limen -d limen --data-only \
  < data/backups/training_samples_YYYY-MM-DD.dump
tar xzf data/backups/mlflow_YYYY-MM-DD.tgz
```

La cartella `data/backups/` è gitignored: va trasportata a parte (chiavetta,
MinIO, asset privato). La produzione NON dipende dal training: il champion
deterministico gira completo con il solo `scripts/init_data.sh`.

## Broker MQTT dei sensori (#260)

Un Mosquitto dedicato (`limen-mosquitto-sensori`, profilo compose `sensori`),
separato da `limen-mosquitto` delle allerte. Accetta solo dispositivi con un
certificato firmato dalla CA dei sensori, che vive in `$LIMEN_SENSORI_DIR`,
fuori dal repo.

```bash
scripts/sensori_ca.sh init      # CA, server, ingestore, healthcheck, ACL (idempotente)
docker compose $(scripts/env.sh args) -f infra/docker/docker-compose.sensori.yml --profile sensori up -d   # sul loopback 127.0.0.1:18883
scripts/sensori_broker_check.sh # anonimo, CA estranea, ACL, revoca: deve dire «tutti i controlli passati»
```

Per l'esposizione: `infra/nginx/mqtt-sensori.stream.conf` (passthrough TCP
sulla 8883, da installare come root), `ufw allow 8883/tcp` e, con l'IP
dinamico della fibra, l'inoltro della 8883 sul router.

Operazioni ricorrenti:

- **La CRL non ha più bisogno di un cron (#306).** Si firma per dieci anni e
  si rigenera a ogni revoca: una CRL scaduta farebbe rifiutare a Mosquitto
  *tutti* i dispositivi, e rinnovarla da un container vorrebbe dire metterci
  la chiave della CA. Dopo il deploy della #306, una volta:
  `scripts/sensori_ca.sh crl` (la CRL ancora in uso è da 90 giorni), poi togliere la riga
  dal crontab. `scripts/sensori_broker_check.sh` avvisa ancora sotto i 30 giorni.
- **Revocare un dispositivo**: `./scripts/sensori_ca.sh revoca <id>`. Rigenera
  la CRL e manda un SIGHUP al broker, che la rilegge senza staccare gli
  altri. Una sessione **già aperta** del revocato resta in piedi fino alla
  sua prossima riconnessione: se serve buttarlo fuori subito,
  `docker restart limen-mosquitto-sensori` (i dispositivi buoni si
  riconnettono da soli).
- **Firmare un dispositivo**: `./scripts/sensori_ca.sh firma <csr> [giorni]`
  (default 730). Il CN della CSR è l'id del dispositivo: minuscole, cifre e
  trattini; `limen-ingestore` e `limen-salute` sono riservati. Un id che ha già
  un certificato valido si rifiuta (due dispositivi parlerebbero come uno);
  per un rinnovo voluto, `SENSORI_RINNOVO=1 ./scripts/sensori_ca.sh firma …`.
- **Cambiata l'ACL** in `infra/mosquitto-sensori/acl`: `scripts/sensori_ca.sh init`
  la ricopia con permessi 0600, poi `docker kill -s HUP limen-mosquitto-sensori`.
- **Scadenze**: `./scripts/sensori_ca.sh stato`. Server e ingestore valgono
  825 giorni e l'init li rinnova sotto i 30; la CA vale 10 anni.
- **Backup**: `$LIMEN_SENSORI_DIR/ca` è insostituibile. Persa la chiave della
  CA, ogni dispositivo va riprovisionato a mano. Va nel backup cifrato,
  mai nel repo. **Rifallo dopo ogni firma o revoca**, `scripts/sensori_broker_check.sh`
  compreso (firma dispositivi di prova): una copia vecchia non sa quali
  seriali sono già stati emessi.
- **Dopo un riavvio del server** controlla `docker ps --filter name=sensori`:
  `unless-stopped` non riavvia un container fermato a mano, e il 15 ottobre
  2026 il broker è rimasto giù una notte così. `docker compose $(scripts/env.sh args) -f infra/docker/docker-compose.sensori.yml --profile sensori up -d` lo riporta su.

### Ingestore v2 (#252)

Il worker legge il broker dei sensori con il certificato `limen-ingestore` e
salva le misure dei dispositivi registrati in `sensor_devices`. Per
accenderlo:

1. `scripts/sensori_ca.sh init` (rende la chiave dell'ingestore leggibile al gruppo,
   0640: il worker gira come `limen` e la legge tramite `group_add`);
2. `IOT__CITTADINI__ENABLED=true` nel `.env`;
3. `make up`: con `LIMEN_SENSORI_DIR` impostato, `docker-compose.sensori-worker.yml`
   monta `$LIMEN_SENSORI_DIR/client` nel worker in `/run/limen-sensori`;
4. nei log del worker, `iot.v2.connesso`.

Spento (`IOT__CITTADINI__ENABLED=false`) nessun messaggio v2 entra: è il
kill switch dei dispositivi di terzi. Ogni scarto è un `iot.v2.scartato` con
l'`esito` (`frequenza`, `quarantena`, `sconosciuto`, `malformato`, `futuro`,
`troppo_vecchio`, `sequenza`, `troppo_grande`, `topic`, `errore`). Un dispositivo messo in quarantena per
frequenza ci resta finché non lo si rimette `online` a mano
(`UPDATE sensor_devices SET status = 'online' WHERE id = …`): il suo LWT non
basta, per scelta.

Un dispositivo che ha perso il contatore di sequenza (flash cancellata,
firmware riscritto) viene scartato con `esito=sequenza` a ogni messaggio,
perché ricomincia da numeri già visti. Dopo aver controllato che sia davvero
lui e non un replay: `UPDATE sensor_devices SET ultima_sequenza = NULL WHERE
id = …`, e il primo messaggio successivo riparte da lì.

### L'ingestore dei sensori con un ruolo suo (#267)

L'ingestore v2 legge messaggi che chiunque abbia un certificato può aver
scritto. Con `IOT__CITTADINI__DB_PASSWORD` nel `.env` (esadecimale, `openssl
rand -hex 24`) scrive come `limen_ingestore` (migrazione 079): osservazioni,
sequenza, ultimo dato e stato, e niente altro — non il livello di un
dispositivo, non i punteggi, non il registro dei registranti. La password la
imposta `limen-core` all'avvio; finché il ruolo non entra, l'ingestore scrive
`iot.v2.ruolo_non_disponibile` e aspetta, senza ripiegare sul ruolo del
worker, mentre il broker tiene i messaggi. Senza la variabile resta sul pool
principale, com'era. Le partizioni le crea comunque il worker col suo ruolo.

### Registrazione dei sensori (#253)

Il modulo in fondo a `#/sensori` è chiuso finché non si mette
`IOT__CITTADINI__REGISTRAZIONE__APERTA=true` nel `.env` (e `make up`).
Prima di aprirlo, controllare che `/tiles/index.json` non elenchi
`sensor_devices` (#269: pg_tileserv come `limen_tiles`, vedi sopra): finché
lo elenca, la posizione esatta di un sensore approvato è pubblica. Una
richiesta non crea un dispositivo: scrive una riga in `sensori_richieste` e
manda una mail a `CONTRIBUTI__DESTINATARI`, con la foto in allegato e i comandi
per decidere. Se la mail non parte, la richiesta non resta.

Si decide **dall'host, dalla radice del repo**: firmare passa da
`scripts/sensori_ca.sh`, e la chiave della CA non entra in nessun container.

```sh
uv run limen sensor requests                     # le richieste in attesa
uv run limen sensor approve 42                    # firma, crea al livello 0, manda il cert
uv run limen sensor reject 42
uv run limen sensor revoke pluvio-matera-01       # CRL + quarantena
uv run limen sensor quarantine pluvio-matera-01
uv run limen sensor quarantine --registrant maker@example.org
uv run limen sensor delete-registrant maker@example.org   # GDPR
```

- `approva` su una richiesta già approvata **rimanda** la mail con lo stesso
  certificato: è il rimedio se la mail non era partita (`sensore.mail_non_partita`).
  Il certificato si salva appena firmato, quindi anche un `approva` fallito a
  metà, rilanciato, non ne firma un secondo. Un dispositivo in quarantena non
  riceve più niente.
- Dopo ogni `approve`, `revoke` o `delete-registrant` la CA è cambiata, e
  la CLI la salva da sola, cifrata, sul bucket del backup (#304). Se nei log
  compare `sensore.ca_senza_backup`, mancano `BACKUP__BUCKET` o
  `BACKUP__PASSPHRASE_CA`: allora resta la copia a mano
  (`cp -a $LIMEN_SENSORI_DIR/ca /srv/backup/limen-sensori/`).
- `delete-registrant` revoca e mette in quarantena i dispositivi, poi
  cancella la mail e le richieste: i dispositivi restano senza registrante,
  le misure restano.
- La quota (`MAX_DISPOSITIVI_PER_REGISTRANTE`) conta anche i dispositivi
  revocati e le richieste in attesa.
