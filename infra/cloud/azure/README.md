# Limen su Microsoft Azure

Gli script di questa cartella portano un'istanza di Limen che gira (lo stack
compose di `make deploy`) su **servizi gestiti di Azure**: Container Apps per
i processi, PostgreSQL Flexible Server per il database, Azure Files per i
volumi. **Si copia tutto**: il database intero con un dump completo
(`limen backup` senza esclusioni, poi `limen restore`, #304) e tutti i file dei
container (la DATA_ROOT e il volume degli oggetti) con `azcopy sync`. Su
Azure non si riscarica e non si ricalcola niente.

> **Open-Meteo non è portata.** Limen la sta togliendo dalle dipendenze di
> terzi; fino ad allora le app usano le `OPENMETEO__*` che metti in `app.env`
> (vuote = API pubblica). Leggi [Open-Meteo](#open-meteo) prima di passare il
> traffico.

> **Il target di produzione del progetto resta il VPS con Docker** (CLAUDE.md,
> «Deployment context»). Questa cartella è un'**alternativa documentata e
> pronta**, non un cambio di target: il codice applicativo non cambia di una
> riga, non importa nessun SDK Azure, e l'object store resta `filesystem`
> (su una share montata). Gli invarianti valgono uguali, vedi
> [Invarianti](#invarianti-come-restano-veri).

- [Architettura](#architettura)
- [Dal compose ad Azure, servizio per servizio](#dal-compose-ad-azure-servizio-per-servizio)
- [Costi](#costi)
- [Prerequisiti](#prerequisiti)
- [Procedura](#procedura)
- [I dati: cosa si copia e dove](#i-dati-cosa-si-copia-e-dove)
- [Open-Meteo](#open-meteo)
- [Invarianti: come restano veri](#invarianti-come-restano-veri)
- [Cosa non viene portato](#cosa-non-viene-portato)
- [Operazioni ricorrenti](#operazioni-ricorrenti)
- [Problemi noti](#problemi-noti)
- [File](#file)

---

## Architettura

```mermaid
flowchart LR
  utente([Browser / client API]) -->|HTTPS 443| ingress

  subgraph rg["Resource group  ·  Italy North"]
    subgraph vnet["VNet 10.40.0.0/16"]
      subgraph aca["Container Apps environment  ·  subnet aca /23  ·  profilo Consumption"]
        ingress["limen-proxy<br/>Caddy · ingress esterno<br/>certificato gestito"]
        web["limen-web<br/>SPA nginx"]
        api["limen-api<br/>FastAPI · 1-3 repliche<br/>scheduler spento"]
        tiles["limen-tiles<br/>pg_tileserv"]
        core["limen-core<br/>APScheduler · UNA replica<br/>migrazioni al boot · senza AI"]
        labagents["limen-lab-agents<br/>tutta l'AI · UNA replica<br/>ruolo limen_lab_agents"]
        mcp["limen-mcp<br/>(facoltativo)"]
        job[["limen-cli<br/>job manuale:<br/>restore · data-status · limen …"]]
      end
      subgraph pgnet["subnet pg /24 (delegata)"]
        pg[("PostgreSQL 16 Flexible<br/>PostGIS · pgvector · pg_cron<br/>db limen + mlflow")]
      end
    end
    files[("Azure Files LRS<br/>oggetti · dati (= DATA_ROOT)")]
    backup[("Azure Files GRS<br/>backup")]
    log[("Log Analytics<br/>tetto giornaliero")]
    dns["DNS privato<br/>*.private.postgres"]
  end

  ingress -->|/| web
  ingress -->|/api/*  /health  /ready  /docs| api
  ingress -->|/tiles/*| tiles
  api --> pg
  tiles -->|ruolo limen_tiles| pg
  core --> pg
  labagents -->|ruolo limen_lab_agents| pg
  job --> pg
  core -.->|OPENMETEO__*: API pubblica, per ora| internet([Open-Meteo])
  api --- files
  core --- files
  labagents --- files
  core -->|backup notturno| backup
  job --- backup
  aca -.log.-> log
  pg -.risolto da.- dns

  origine["Server di origine<br/>(compose)"] -->|01-esporta.sh: dump completo| export[("DATA_ROOT/.limen-azure")]
  export -->|03-copia-dati.sh: azcopy| backup
  origine -->|03-copia-dati.sh: azcopy sync<br/>DATA_ROOT + limen-objects| files
```

**Flusso del dato**: il browser parla solo con `limen-proxy`, unico ingresso
pubblico. Caddy ha le stesse rotte del proxy del compose e smista su app
**interne** dell'ambiente, raggiungibili per nome (`http://limen-api`, …).
API, core, lab-agents, tile e job raggiungono PostgreSQL su un indirizzo **privato**:
il server non ha IP pubblico (`publicNetworkAccess: Disabled`). Il core
scrive il backup notturno su una share di un **secondo** storage account,
geo-ridondante.

**Due fasi dello stesso template** (`main.bicep`, idempotente):

| Fase | `deployApps` | Cosa crea | Perché separata |
|---|---|---|---|
| Infrastruttura | `false` | VNet, DNS privato, PostgreSQL, storage, Log Analytics, ambiente, job `limen-cli` | `limen restore` si rifiuta con altri client connessi: API, core e lab-agents non devono esistere ancora |
| App | `true` | in più proxy, web, api, tiles, core, lab-agents (e mcp) | `limen-core` applica al boot le migrazioni successive al backup e imposta le password dei ruoli ristretti; l'API e lab-agents aspettano lo schema |

## Dal compose ad Azure, servizio per servizio

| Compose (`infra/docker/`) | Azure | Risorse | Note |
|---|---|---|---|
| `postgres` (immagine `limen/postgres`, PostGIS 3.5 + pgvector + pg_cron) | PostgreSQL Flexible Server 16 | D4ds_v5, 4 vCore / 16 GiB, 256 GiB SSD con autogrow | estensioni in `azure.extensions`; `pg_cron` in `shared_preload_libraries`, con riavvio fatto da `02-infrastruttura.sh`; backup automatico 14 giorni (PITR) |
| `api` | Container App `limen-api`, ingress interno | 1 vCPU / 2 GiB, 1-3 repliche | `SCHEDULER__ENABLED=false`, probe `/health` e `/ready` |
| `core` | Container App `limen-core`, senza ingress | 4 vCPU / 8 GiB, **min = max = 1** | `limen worker`: migrazioni, scheduler, `LLM__PROVIDER=none` e nessuna chiave di modelli; il massimo del profilo Consumption, il compose gli dà 8 GiB |
| `lab-agents` | Container App `limen-lab-agents`, senza ingress | 0,5 vCPU / 1 GiB, **min = max = 1** | `limen lab agents`: tutta l'AI, stessa immagine e tag di core; si collega come `limen_lab_agents` (password `LIMEN_AZ_LAB_AGENTS_PASSWORD`, generata in `.segreti.env`), senza password di tile, lab né posta |
| `lab`, `lab-api`, `lab-updater` | — | — | non portati: è il laboratorio di ricerca, che segue `main` sull'host, fuori dall'export cloud |
| `pg_tileserv` | Container App `limen-tiles`, ingress interno | 0,5 vCPU / 1 GiB | ruolo `limen_tiles`, `sslmode=require` |
| `frontend-static` | Container App `limen-web`, ingress interno | 0,25 vCPU / 0,5 GiB | stessa immagine GHCR; `/rilievo/` da `dati/tiles`, copiata dall'origine |
| `proxy` (Caddy) | Container App `limen-proxy`, **ingress esterno** | 0,25 vCPU / 0,5 GiB | `Caddyfile` di questa cartella; TLS lo termina l'ingress |
| profilo `meteo` (Open-Meteo + sync) | — | — | non portato, vedi [Open-Meteo](#open-meteo) |
| `mcp` (profilo `agenti`) | Container App `limen-mcp`, ingress esterno | 0,5 vCPU / 1 GiB | solo con `LIMEN_AZ_MCP=true`; `MCP_ADMIN_TOKEN` generato |
| volume `limen-objects` | share `oggetti` | Standard LRS | `OBJECT_STORE__BACKEND=filesystem`, nessun SDK |
| `DATA_ROOT` e le cartelle montate dal compose (dataset, report, geodati e raster, archivio radar, EGMS, mlruns, tile del rilievo, …) | share `dati` | Standard LRS, quota 4 TiB (si paga l'usato) | montata **allo stesso percorso** della DATA_ROOT di origine; le altre cartelle come `subPath`, negli stessi percorsi del compose |
| MinIO / bucket `BACKUP__*` | share `backup`, storage account **GRS** separato | Cool | `BACKUP__BACKEND=filesystem`, `BACKUP__ROOT=/mnt/backup` |
| `docker exec limen-core limen …` | job `limen-cli` | come il core | `esegui_job` in `scripts/_comune.sh` |
| log json-file (3×10 MB) | Log Analytics | 30 giorni, tetto 1 GB/giorno | il tetto è `LIMEN_AZ_LOG_GB_GIORNO` |

Immagini: le stesse che GHCR pubblica a ogni push su `main`
(`ghcr.io/agent-engineering-studio/limen-api`, `-web`), con **lo stesso tag
del server di origine** (`sha-<commit>`). Niente registry su Azure.

## Costi

Prezzi di listino **pay-as-you-go in USD**, regione **Italy North**, letti
dall'[Azure Retail Prices API](https://prices.azure.com/api/retail/prices) il
**6 dicembre 2026**. IVA esclusa. Sono stime: prima di decidere, rifai il
conto con il [calcolatore prezzi](https://azure.microsoft.com/pricing/calculator/)
nella valuta del tuo contratto. Un mese = 730 ore.

### Prezzi unitari usati

| Voce | Prezzo |
|---|---|
| PostgreSQL Flexible, General Purpose Ddsv5 | 0,106 $/vCore/ora (D4ds_v5 = 0,424 $/h) |
| PostgreSQL Flexible, Burstable B2ms | 0,1592 $/h |
| PostgreSQL storage SSD | 0,1369 $/GiB/mese; backup fino al 100 % dello storage incluso |
| Container Apps Consumption, vCPU attiva | 0,000034 $/vCPU-s |
| Container Apps Consumption, vCPU inattiva | 0,000004 $/vCPU-s |
| Container Apps Consumption, memoria | 0,000004 $/GiB-s (attiva o inattiva) |
| Container Apps, franchigia mensile per sottoscrizione | 180.000 vCPU-s, 360.000 GiB-s, 2 M richieste (≈ 7,6 $) |
| Azure Files Standard (transaction optimized) LRS | 0,06 $/GiB usato/mese + operazioni (0,015 $ per 10.000 scritture) |
| Azure Files Cool | 0,015 $/GiB/mese (LRS); GRS circa il doppio |
| Log Analytics, ingestione | 2,99 $/GB oltre i 5 GB gratuiti al mese |
| Traffico in uscita | primi 100 GB/mese gratis, poi 0,087 $/GB |
| DNS privato | 0,50 $/zona/mese |

Una replica è **inattiva** (prezzo vCPU ridotto di 8,5 volte) quando sta al
numero minimo di repliche, usa meno di 0,01 vCPU e muove meno di 1000 byte/s.
Il core lo è fra uno sweep e l'altro; per questo la stima usa una quota di
tempo attivo, e la colonna «massimo» la assume sempre attiva.

Il profilo **Consumption** non ha costi fissi di ambiente. La tariffa di
gestione del piano Dedicated (0,10 $/h) si paga solo con un profilo Dedicated,
un private endpoint sull'ambiente o le finestre di manutenzione pianificata.
Questo template non usa nessuno dei tre.

### Stima mensile: produzione (Italia intera, 312.000 celle)

| Componente | Configurazione | Ipotesi | Tipico | Massimo |
|---|---|---|---:|---:|
| PostgreSQL | D4ds_v5, 4 vCore / 16 GiB | sempre acceso | 309,5 $ | 309,5 $ |
| Storage PostgreSQL | 256 GiB (database completo ~53 GB) | backup automatici inclusi | 35 $ | 35 $ |
| Core | 4 vCPU / 8 GiB, 1 replica | attivo 40 % del tempo | 252 $ | 441 $ |
| Lab-agents | 0,5 vCPU / 1 GiB, 1 replica | quasi sempre inattivo (massimo: sempre attivo) | 16 $ | 55 $ |
| API | 1 vCPU / 2 GiB, 1-3 repliche | attiva 20 %, 1 replica | 47 $ | 330 $ (3 repliche sempre attive) |
| pg_tileserv | 0,5 vCPU / 1 GiB | quasi sempre inattivo | 16 $ | 110 $ (2 repliche) |
| Proxy + SPA | 2 × 0,25 vCPU / 0,5 GiB | | 20 $ | 138 $ (3 + 2 repliche) |
| Franchigia Container Apps | | | −7,6 $ | −7,6 $ |
| Azure Files | ~90 GiB in uso (la DATA_ROOT di origine a dicembre 2026) + operazioni | l'archivio radar cresce ogni notte | 8 $ | 25 $ (300 GiB) |
| Share di backup (GRS, Cool) | dump di migrazione (~15-20 GB) + 30 notturni da ~200 MB | | 1 $ | 2 $ |
| Log Analytics | tetto 1 GB/giorno | 10 GB/mese | 15 $ | 75 $ |
| Traffico in uscita | mappa pubblica | < 100 GB/mese | 0 $ | 9 $ |
| DNS privato, VNet | | | 0,5 $ | 0,5 $ |
| **Totale** | | | **≈ 716 $/mese** | **≈ 1.525 $/mese** |

Il «massimo» non è il caso tipico: è il tetto con ogni replica al massimo e
sempre attiva, utile per fissare un budget con allarme (vedi sotto).

### Stima mensile: prova (una o due regioni)

Per provare la migrazione o servire un pilota (`INSTALLAZIONE__REGIONI` con
poche regioni in `app.env`):

| Componente | Configurazione | Tipico |
|---|---|---:|
| PostgreSQL | Burstable B2ms, 2 vCore / 8 GiB, 128 GiB (il dump è completo) | 134 $ |
| Core | 2 vCPU / 4 GiB (`LIMEN_AZ_CORE_CPU=2.0`, `_MEMORY=4Gi`) | 126 $ |
| API, tile, proxy, SPA | come sopra, 1 replica | 85 $ |
| Files, log, rete, franchigia | | 15 $ |
| **Totale** | | **≈ 360 $/mese** |

Il Burstable accumula crediti CPU e li spende negli sweep. Su Italia intera
li esaurisce: lo sweep orario sfora l'ora, e il core lo segnala con
`job_runs` in ritardo. Per l'Italia intera serve il General Purpose.

### Costi una tantum

| Voce | Costo |
|---|---|
| Ripristino del dump completo (job 4 vCPU per ~1-2 ore) | ~1 $ |
| Copia dei dati (traffico in ingresso su Azure) | gratis; l'uscita dal server di origine la conta il suo fornitore |
| Operazioni di scrittura della prima copia (~90 GB, centinaia di migliaia di file del radar) | ~2 $ |

### Come risparmiare

| Leva | Effetto | Prezzo |
|---|---|---|
| **Istanza riservata** PostgreSQL Ddsv5 | 1 anno: 557 $/vCore, cioè **185,7 $/mese** invece di 309,5 (−40 %). 3 anni: 1.114 $/vCore, cioè **123,8 $/mese** (−60 %) | impegno anticipato |
| Savings plan per il calcolo | sconto sulle vCPU di Container Apps | impegno orario per 1 o 3 anni |
| Core 2 vCPU / 4 GiB | −126 $ (tipico) | sweep nazionale più lento: verifica che stia nell'ora (`limen jobs`) |
| Cancellare `migrazione/` dalla share `backup` dopo il passaggio | ~0,5 $/mese | il dump completo resta solo nei backup automatici del database |
| Tetto dei log a 0,2 GB/giorno | −60 $ al massimo | meno storia per il debug |
| Spegnere un ambiente di prova | `az postgres flexible-server stop` (fino a 7 giorni) e `az containerapp update --min-replicas 0` | lo storage resta a pagamento |

**Budget con allarme**, da impostare subito dopo il deploy:

```sh
az consumption budget create --budget-name limen-mensile --amount 800 \
  --category cost --time-grain monthly \
  --start-date "$(date -u +%Y-%m-01)" --end-date 2030-12-31 \
  --resource-group "$AZ_RESOURCE_GROUP"
```

### Confronto con il VPS

Il server dedicato di oggi costa una frazione di questa cifra: è la ragione
per cui il target del progetto resta il VPS. Azure si paga in cambio di un
database gestito (patch, PITR, failover opzionale), di un riavvio automatico
dei processi, di certificati e rete gestiti, e di nessun hardware da
seguire: niente disco degradato, niente host in sospensione.

## Prerequisiti

**Tutti gli script girano sul server di origine**, quello dello stack compose:
leggono il core e i suoi volumi da lì. Servono:

- i container dello stack (`limen-core`, e `limen-frontend-static` per il
  rilievo), accesi o fermi, e l'utente nel gruppo `docker`
- Azure CLI ≥ 2.60 con l'estensione `containerapp` (la installa
  `00-prerequisiti.sh`) e Bicep (`az bicep install`)
- `python3`, `openssl`, `curl`, bash ≥ 3.2. **AzCopy non serve**: gira in
  un container con i volumi del core, dall'immagine locale `limen-azcopy`
  che `03-copia-dati.sh` costruisce una volta (alpine con `gcompat` e il
  binario ufficiale da `aka.ms/downloadazcopy-v10-linux`)
- spazio libero nella DATA_ROOT pari a circa un terzo del database (il dump
  completo, ~15-20 GB a dicembre 2026), più lo stesso per la cartella di
  lavoro mentre `limen backup` lo scrive
- un account con ruolo **Owner** o **Contributor + User Access Administrator**
  sulla sottoscrizione (il template crea VNet e delega subnet)

**Sulla sottoscrizione**: quota di vCore per `Standard_D4ds_v5` (o lo SKU
scelto) in PostgreSQL Flexible nella regione. `00-prerequisiti.sh` controlla
che lo SKU esista nella regione; la quota si vede in «Quotas» del portale.

## Procedura

```sh
cd infra/cloud/azure
cp config.env.example config.env      # sottoscrizione, regione, dimensioni
cp app.env.example app.env            # le chiavi e le variabili del .env di origine che servono
az login

./scripts/00-prerequisiti.sh          # strumenti, login, provider, SKU, core — non crea niente
./scripts/01-esporta.sh               # dump COMPLETO del database in DATA_ROOT/.limen-azure
./scripts/02-infrastruttura.sh        # rete, PostgreSQL, storage, ambiente, job (10-20 min)
./scripts/03-copia-dati.sh            # tutti i file su Azure Files, e il dump sulla share backup
./scripts/04-ripristina.sh            # limen restore del dump, dal job
./scripts/05-avvia.sh                 # le app; aspetta /ready; lega il dominio se c'è
./scripts/06-verifica.sh --dati       # HTTP, core, data-status, jobs
```

### Cosa fa ogni passo

**`01-esporta.sh`**: esegue nel core in funzione lo stesso `limen backup`
del passo notturno, ma **senza esclusioni**: `BACKUP__SOLO_SCHEMA=[]` e
`BACKUP__ESCLUSE` ridotta a `public.tmp_*`. Il backup notturno salva solo lo
schema delle tabelle calde o ricaricabili (partizioni di `risk_assessments`,
`model_runs`, PAI, IFFI, OSM, …) e lascia fuori lo schema `sorgenti`; questo
dump le porta tutte, ~53 GB di database a dicembre 2026. Produce
`pg_dump --format=custom`, i ruoli, il registry MLflow e il `manifest.json`
con sha256 e **numero di righe di ogni tabella**. Scrive in
`$DATA_ROOT/.limen-azure/` (un bind mount, non il disco del container). Non
ferma niente e non tocca il bucket `BACKUP__*` del server. Poi
`ruoli_azure.py`, eseguito nel core, adatta `ruoli.sql`: su Azure
l'amministratore non è superuser, quindi lo script toglie i ruoli che il
server gestisce da sé (l'amministratore `limen`, `postgres`, `azure*`,
`pg_*`), gli attributi SUPERUSER, REPLICATION e BYPASSRLS, e le clausole
`GRANTED BY`; riscrive sha256 e byte nel manifest. L'originale resta come
`ruoli.sql.origine`.

**`02-infrastruttura.sh`**: `main.bicep` con `deployApps=false`. Genera e
salva in `.segreti.env` (permessi 600, ignorato da git) la password
dell'amministratore, quella di `limen_tiles` e i token, se `config.env` li
lascia vuoti. Rilanciato, li riusa. Riavvia PostgreSQL una volta, perché
`shared_preload_libraries` lo richiede, e crea sulla share `dati` le
sottocartelle che le app montano.

**`03-copia-dati.sh`**: copia i file, vedi [I dati](#i-dati-cosa-si-copia-e-dove).
Rieseguibile e incrementale.

**`04-ripristina.sh`**: si rifiuta se le app esistono già. Esegue nel job
`limen restore --conferma --chiave backup/<istante>/` con
`BACKUP__ROOT=/mnt/backup/migrazione`: sha256 di ogni file, ruoli,
`pg_restore --clean --no-owner`, conteggio delle righe di **ogni** tabella
contro il manifest, `ensure_partitions()` e `refresh_latest_risk()`. Due
differenze dal ripristino notturno: la cartella di lavoro (`TMPDIR`) sta
sulla share `dati`, perché decine di GB non entrano nel disco effimero del
job; e `BACKUP__VERSIONI_DA_DIMENTICARE=[]`, perché le tabelle ricaricabili
arrivano piene e le loro versioni in `dataset_versions` sono vere. Un
ripristino incompleto esce con errore, mai con «fatto».

**`05-avvia.sh`**: `main.bicep` con `deployApps=true`. Al boot `limen-core`
applica le migrazioni più nuove del dump (con lo stesso tag non ce ne sono),
imposta le password dei ruoli ristretti (`limen_tiles`, `limen_lab_agents`) e
crea il database `mlflow` se manca; API e lab-agents aspettano lo schema. Con `LIMEN_AZ_DOMINIO`
stampa i record DNS da creare (CNAME verso l'FQDN dell'ingress, TXT
`asuid.<dominio>`) e, quando risolvono, lega il dominio con un certificato
gestito, rinnovato da Azure.

**`06-verifica.sh`**: `/health`, `/ready`, la SPA, `/api/status/jobs`,
`/tiles/index.json`. Controlla anche che core e lab-agents abbiano **una** replica in
esecuzione. Con `--dati`, nel job, esegue `limen data-status` e
`limen jobs`: i layer statici risultano caricati come sull'origine.

**Cosa si riempie da solo, e quando**: niente da ricostruire. Mappa,
previsioni, catena FWI, riferimenti GloFAS, vettori ISPRA e fattori per
cella arrivano dal dump; il primo sweep orario aggiunge l'ora nuova.

### Passare il traffico

1. Lascia l'origine accesa e verifica Azure con `06-verifica.sh --dati`.
2. Ferma il core dell'origine (`docker stop limen-core`): da qui in poi
   lo stato cambia solo su Azure. `docker stop`, non `docker rm`: gli script
   leggono i volumi anche da un container fermo.
3. Rifai `01-esporta.sh` (con il core fermo usa un container usa e getta
   dalla stessa immagine, con il suo ambiente e i suoi volumi: lo scheduler
   non riparte), poi `03-copia-dati.sh`, che copia solo i file cambiati
   dalla prima volta, e il ripristino: vedi «Rifare il ripristino».
4. Sposta il DNS del dominio sull'ingress di Azure (`05-avvia.sh` con
   `LIMEN_AZ_DOMINIO`).

### Rifare il ripristino

`04-ripristina.sh` non sovrascrive un database con le app attaccate. Per
rifarlo:

```sh
for a in api core lab-agents mcp tiles; do
  az containerapp delete -n "${LIMEN_AZ_NOME:-limen}-$a" -g "$AZ_RESOURCE_GROUP" --yes 2>/dev/null
done
./scripts/04-ripristina.sh backup/<istante>/
./scripts/05-avvia.sh
```

Il database viene ricreato oggetto per oggetto (`pg_restore --clean`). Se è a
una migrazione diversa da quella del backup, `limen restore` si rifiuta.
Allora ricrea il database: `az postgres flexible-server db delete` e poi
`02-infrastruttura.sh`.

## I dati: cosa si copia e dove

`03-copia-dati.sh` lancia `azcopy sync` in un container con i volumi del
core (`--volumes-from limen-core:ro`), quindi legge i volumi Docker con
nome e i bind mount negli **stessi percorsi che vede l'app**, senza root
sull'host:

| Sull'origine | Su Azure | Peso (dicembre 2026) |
|---|---|---:|
| volume `limen-objects` (`/var/lib/limen/objects`) | share `oggetti` | trascurabile |
| tutta la DATA_ROOT | share `dati`, montata allo **stesso percorso** | ~89 GB |
| ↳ `geoserver/` (mosaici PAI, IFFI, DTM, CORINE) | `dati/geoserver`, montata su `/data` | 42,5 GB |
| ↳ `dpc-radar/` (archivio radar) | `dati/dpc-radar` | 36,5 GB |
| ↳ `osm/`, `firms-client/`, `reports/`, `egms-client/`, `radar/`, `susceptibility/`, `geologia_100k/`, `archivio/`, `copernicus-ems/`, `datasets/`, `tiles/`, `mlruns/`, `models/`, … | le stesse sottocartelle | ~10 GB |
| una cartella che il `.env` sposta fuori dalla DATA_ROOT (`LIMEN_DATASETS_DIR`, `LIMEN_REPORTS_HOST_DIR`, `LIMEN_MLRUNS_DIR`, `GEOSERVER_SHAPEFILE_DIR`, `LIMEN_DEM_TILES_DIR`) | la sua sottocartella di `dati`, montata dove la monta il compose | — |
| `$DATA_ROOT/.limen-azure/export` (il dump di `01-esporta.sh`) | share `backup`, sotto `migrazione/` | ~15-20 GB |

Perché la share `dati` sta **allo stesso percorso** della DATA_ROOT di
origine: i percorsi assoluti che il `.env` si porta dietro
(`RADAR_ARCHIVE__CARTELLA`, `LIMEN_DEM_RASTER`, …) restano veri, in `app.env`
così come sono. Le cartelle che il compose monta a
parte (`/var/lib/limen/datasets`, `/reports`, `/egms`, `/mlruns`, `/data`)
sono `subPath` della stessa share, come i default del compose.

Perché il dump va sotto `migrazione/` e non `backup/`: il backup notturno
di Azure confronta le sue righe con l'ultimo backup sano (`soglia_crollo`);
un dump completo nella stessa cartella lo farebbe sembrare crollato per sempre
e fermerebbe la retention.

`azcopy sync` confronta data e dimensione: rilanciato copia solo ciò che manca
o è cambiato, e non cancella niente su Azure. La prima copia dura quanto la
banda in uscita del server (~90 GB: un paio d'ore a 100 Mbit/s); la seconda,
al passaggio, minuti. azcopy da Linux non conserva la data di modifica dei
file: se su Azure rilanci il bootstrap statico, la sua impronta (data e
dimensione della sorgente) li vede cambiati e ricalcola. È un costo, non un
errore; i fattori per cella arrivano comunque già calcolati dal dump. Da
questo passo **non si copia** il volume
`openmeteo-data` né i volumi di Caddy, MinIO, GeoServer e Mosquitto.

## Open-Meteo

Non è portata, né come istanza né come archivio: Limen la sta togliendo dalle
dipendenze di terzi, e su Azure si aspetta quella versione. Fino ad allora
le app leggono `OPENMETEO__FORECAST_URL` e `OPENMETEO__ARCHIVE_URL` da
`app.env`:

- **vuote** ⇒ l'API pubblica, con il tetto di 10.000 chiamate al giorno.
  Lo sweep nazionale lo supera: alluvione e incendio vanno in «non misurato»
  (grigio sulla mappa, fuori dall'indice di attenzione, mai zero) su gran
  parte dell'Italia (#142). La frana regge meglio, ma anche la sua componente
  meteo passa da lì. Va bene per provare l'installazione, **non per passare
  il traffico** di produzione;
- **un'istanza raggiungibile** (per esempio quella del server di origine,
  esposta su HTTPS) ⇒ come oggi.

## Invarianti: come restano veri

| Invariante (CLAUDE.md) | Su Azure |
|---|---|
| No cloud SDK / `ObjectStore` solo via factory | nessun cambio al codice: `OBJECT_STORE__BACKEND=filesystem` su una share SMB montata |
| PostgreSQL 16 + PostGIS, `asyncpg`, migrazioni a checksum | stesso server major, stesse estensioni; le migrazioni le applica l'API come nel compose |
| APScheduler **nel core**, una replica | `limen-core` con `minReplicas = maxReplicas = 1`; `SCHEDULER__ENABLED=false` nell'API e in lab-agents |
| `pg_cron` opzionale | abilitato (`azure.extensions`, `shared_preload_libraries`, `cron.database_name=limen`); i job restano in APScheduler |
| Porte pubblicate solo sul loopback, esposizione via reverse proxy su 443 | un solo ingresso esterno (`limen-proxy`, HTTPS); tutte le altre app hanno ingress interno; PostgreSQL senza IP pubblico |
| Backup notturno fuori dal server | share su uno storage account **separato** e **GRS**; in più i backup automatici di PostgreSQL (PITR, 14 giorni) |
| «Non misurato» ≠ «nessun pericolo» / Open-Meteo propria | Open-Meteo **non** è portata (vedi sopra): con l'API pubblica il degrado resta visibile come grigio, mai come zero |
| Un solo endpoint di inferenza (LiteLLM) | il gateway **non** è portato (vedi sotto): i racconti tornano al testo deterministico, mappa e allerte non dipendono da un LLM |
| Nessuna autenticazione utente | nessuna aggiunta: Entra ID / Easy Auth **non** si attivano sull'ingress |
| Attribuzione Copernicus | la SPA è la stessa immagine: l'attribuzione resta |

## Cosa non viene portato

| Cosa | Perché | Se serve |
|---|---|---|
| Gateway LLM (LiteLLM + llama-swap) | niente GPU nel profilo Consumption; il gateway è un sistema a parte | `ANTHROPIC_API_KEY` in `app.env` (ruoli su Claude, sotto `LLM__ANTHROPIC_BUDGET_MENSILE_USD`), oppure LiteLLM come Container App in più con `LLM__LLAMACPP_BASE_URL` |
| GeoServer e il suo PostGIS | opzionale anche nel compose (`LIMEN_GEOSERVER=1`); i vettori stanno nel database di Limen dal #426 | — |
| Rete sensori (MQTT, `/sensori/v2/*`, CA) | ha una sua CA e un broker TCP, che Container Apps espone solo con ingress TCP dedicato | resta sul server di origine, o un passo dedicato |
| Open-Meteo (istanza, sync e archivio ERA5-Land) | in uscita dalle dipendenze di Limen | vedi [Open-Meteo](#open-meteo) |
| Laboratorio di ricerca (`lab`, `lab-api`, `lab-updater`) | segue `main` sull'host, fuori dall'export cloud; `lab-agents` (l'AI di servizio) invece sì | job manuale `limen-cli` con `limen lab …` |
| Knowledge graph | sidecar di un altro repository, «advisory only» | `KG__ENABLED` e `KG__BASE_URL` in `app.env` |

## Operazioni ricorrenti

```sh
# un comando limen qualunque (stessi env e volumi del core); in una bash a
# parte, perché _comune.sh imposta `set -euo pipefail`
bash -c '. scripts/_comune.sh && carica_config && esegui_job "limen jobs"'

# log
az containerapp logs show -n limen-core -g "$AZ_RESOURCE_GROUP" --follow
az containerapp job execution list -n limen-cli -g "$AZ_RESOURCE_GROUP" -o table

# aggiornare Limen: nuovo tag in config.env, poi
./scripts/05-avvia.sh                 # nuove revisioni; limen-core migra al boot

# tornare indietro: il tag di prima in config.env, poi 05-avvia.sh
# (solo se fra i due tag non ci sono migrazioni: altrimenti PITR del database)

# backup a mano / elenco (share GRS)
bash -c '. scripts/_comune.sh && carica_config && esegui_job "limen backup && limen backup elenco"'

# ripristino a un istante (PITR, crea un server nuovo)
az postgres flexible-server restore -g "$AZ_RESOURCE_GROUP" \
  --name limen-pg-ripristino --source-server <nome del server> \
  --restore-time 2026-12-06T08:00:00Z

# eliminare tutto (chiede il nome del gruppo)
./scripts/99-elimina.sh
```

## Problemi noti

| Sintomo | Causa | Rimedio |
|---|---|---|
| `limen restore` si ferma su `ruoli: …` | un attributo o un ruolo che Azure rifiuta e che `ruoli_azure.py` non conosce | togli la riga da `ruoli.sql.origine` in `$DATA_ROOT/.limen-azure/export/backup/<istante>/`, rilancia `ruoli_azure.py` su quella cartella (ricalcola lo sha256), poi `03-copia-dati.sh` e `04-ripristina.sh` |
| `pg_restore: … extension "…" is not allow-listed` | estensione nuova non in `azure.extensions` | aggiungila al parametro `pgExt` in `main.bicep`, rilancia `02-infrastruttura.sh` |
| `CREATE EXTENSION pg_cron` fallisce | riavvio dopo `shared_preload_libraries` non avvenuto | `az postgres flexible-server restart`; pg_cron resta comunque opzionale |
| un container si ferma su `subPath … not found` | sottocartella della share mancante | rilancia `02-infrastruttura.sh` (le ricrea) |
| alluvione e incendio grigi su gran parte dell'Italia | `OPENMETEO__*` vuote: tetto dell'API pubblica | vedi [Open-Meteo](#open-meteo) |
| `azcopy` si ferma su `AuthorizationFailure` o `403` | SAS scaduta (24 ore) o orologio dell'host sfasato | rilancia `03-copia-dati.sh`: rigenera la SAS e riprende da dove era |
| `01-esporta.sh` si ferma su `No space left on device` | il dump completo e la cartella di lavoro stanno nella DATA_ROOT | libera spazio (circa due terzi del database) e rilancia |
| `limen restore` si ferma su `No space left` | `TMPDIR` non sulla share | è già sulla share `dati` in `04-ripristina.sh`; controlla la quota (`LIMEN_AZ_DATI_GB`) |
| `/api/*` risponde 404 dal proxy | l'ingress interno instrada per `Host` | il `Caddyfile` imposta `Host {upstream_hostport}`: controlla che il nome dell'app sia `${LIMEN_AZ_NOME}-api` |
| lo sweep orario sfora l'ora | core o database sottodimensionati | `limen jobs` per la durata; core a 4 vCPU e database General Purpose |
| IP dei client tutti uguali nei log dell'API | l'ingress fa da proxy | Caddy passa il primo `X-Forwarded-For` come `X-Real-IP` (`trusted_proxies private_ranges`) |

## File

```
infra/cloud/azure/
├── README.md               questo file
├── main.bicep              l'infrastruttura e le app (due fasi, idempotente)
├── Caddyfile               le rotte del proxy, iniettate nel container come variabile
├── config.env.example      → config.env (sottoscrizione, regione, dimensioni)
├── app.env.example         → app.env (chiavi e variabili dell'app, diventano secret)
└── scripts/
    ├── _comune.sh          config, segreti, deploy, esegui_job, azcopy_da
    ├── 00-prerequisiti.sh
    ├── 01-esporta.sh       dump completo del database
    ├── ruoli_azure.py      adatta ruoli.sql a un amministratore non superuser
    ├── 02-infrastruttura.sh
    ├── 03-copia-dati.sh    DATA_ROOT, oggetti e dump su Azure Files
    ├── 04-ripristina.sh
    ├── 05-avvia.sh
    ├── 06-verifica.sh
    └── 99-elimina.sh
```

`config.env`, `app.env` e `.segreti.env` sono ignorati da git: contengono le
password del database e le chiavi delle sorgenti. **Tieni una copia di
`.segreti.env` fuori dalla macchina**: senza, il database si raggiunge solo
reimpostando la password dal portale.
