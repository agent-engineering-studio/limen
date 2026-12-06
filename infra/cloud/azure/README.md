# Limen su Microsoft Azure

Gli script di questa cartella portano un'istanza di Limen che gira (lo stack
compose di `make deploy`) su **servizi gestiti di Azure**: Container Apps per
i processi, PostgreSQL Flexible Server per il database, Azure Files per i
volumi. Lo stato si sposta con il **backup** di Limen (`limen backup` /
`limen restore`, #304). Tutto ciò che si può ricalcolare si ricalcola su
Azure.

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
        worker["limen-worker<br/>APScheduler · UNA replica"]
        meteo["limen-meteo<br/>Open-Meteo + 2 sync"]
        mcp["limen-mcp<br/>(facoltativo)"]
        job[["limen-cli<br/>job manuale:<br/>restore · statici · data-status"]]
      end
      subgraph pgnet["subnet pg /24 (delegata)"]
        pg[("PostgreSQL 16 Flexible<br/>PostGIS · pgvector · pg_cron<br/>db limen + mlflow")]
      end
    end
    files[("Azure Files LRS<br/>oggetti · dati · mlruns · openmeteo")]
    backup[("Azure Files GRS<br/>backup")]
    log[("Log Analytics<br/>tetto giornaliero")]
    dns["DNS privato<br/>*.private.postgres"]
  end

  ingress -->|/| web
  ingress -->|/api/*  /health  /ready  /docs| api
  ingress -->|/tiles/*| tiles
  api --> pg
  tiles -->|ruolo limen_tiles| pg
  worker --> pg
  job --> pg
  worker -->|OPENMETEO__FORECAST_URL| meteo
  api --- files
  worker --- files
  worker -->|backup notturno| backup
  job --- backup
  aca -.log.-> log
  pg -.risolto da.- dns

  origine["Server di origine<br/>(compose)"] -->|01-esporta.sh: limen backup| export[(cartella locale)]
  export -->|03-ripristina.sh: azcopy| backup
```

**Flusso del dato**: il browser parla solo con `limen-proxy`, unico ingresso
pubblico. Caddy ha le stesse rotte del proxy del compose e smista su app
**interne** dell'ambiente, raggiungibili per nome (`http://limen-api`, …).
API, worker, tile e job raggiungono PostgreSQL su un indirizzo **privato**:
il server non ha IP pubblico (`publicNetworkAccess: Disabled`). Il worker
scrive il backup notturno su una share di un **secondo** storage account,
geo-ridondante.

**Due fasi dello stesso template** (`main.bicep`, idempotente):

| Fase | `deployApps` | Cosa crea | Perché separata |
|---|---|---|---|
| Infrastruttura | `false` | VNet, DNS privato, PostgreSQL, storage, Log Analytics, ambiente, job `limen-cli` | `limen restore` si rifiuta con altri client connessi: API e worker non devono esistere ancora |
| App | `true` | in più proxy, web, api, tiles, worker, meteo (e mcp) | l'API applica al boot le migrazioni successive al backup |

## Dal compose ad Azure, servizio per servizio

| Compose (`infra/docker/`) | Azure | Risorse | Note |
|---|---|---|---|
| `postgres` (immagine `limen/postgres`, PostGIS 3.5 + pgvector + pg_cron) | PostgreSQL Flexible Server 16 | D4ds_v5, 4 vCore / 16 GiB, 128 GiB SSD con autogrow | estensioni in `azure.extensions`; `pg_cron` in `shared_preload_libraries`, con riavvio fatto da `02-infrastruttura.sh`; backup automatico 14 giorni (PITR) |
| `api` | Container App `limen-api`, ingress interno | 1 vCPU / 2 GiB, 1-3 repliche | `SCHEDULER__ENABLED=false`, probe `/health` e `/ready` |
| `worker` | Container App `limen-worker`, senza ingress | 4 vCPU / 8 GiB, **min = max = 1** | il massimo del profilo Consumption; il compose gli dà 8 GiB |
| `pg_tileserv` | Container App `limen-tiles`, ingress interno | 0,5 vCPU / 1 GiB | ruolo `limen_tiles`, `sslmode=require` |
| `frontend-static` | Container App `limen-web`, ingress interno | 0,25 vCPU / 0,5 GiB | stessa immagine GHCR; `/rilievo/` dalla share `dati/tiles` |
| `proxy` (Caddy) | Container App `limen-proxy`, **ingress esterno** | 0,25 vCPU / 0,5 GiB | `Caddyfile` di questa cartella; TLS lo termina l'ingress |
| profilo `meteo` (Open-Meteo + sync IFS e ICON) | Container App `limen-meteo`, tre container nello stesso pod | 2 vCPU / 4 GiB in tutto | stessa share, come i tre servizi del profilo compose |
| `mcp` (profilo `agenti`) | Container App `limen-mcp`, ingress esterno | 0,5 vCPU / 1 GiB | solo con `LIMEN_AZ_MCP=true`; `MCP_ADMIN_TOKEN` generato |
| volume `limen-objects` | share `oggetti` | Standard LRS | `OBJECT_STORE__BACKEND=filesystem`, nessun SDK |
| `DATA_ROOT` (dataset, report, geodati, tile del rilievo) | share `dati` | Standard LRS, quota 512 GiB | stessi percorsi nel container (`subPath`) |
| `mlruns` | share `mlruns` | Standard LRS | `SCORING__MLFLOW_ARTIFACT_ROOT` |
| MinIO / bucket `BACKUP__*` | share `backup`, storage account **GRS** separato | Cool | `BACKUP__BACKEND=filesystem`, `BACKUP__ROOT=/mnt/backup` |
| `docker exec limen-worker limen …` | job `limen-cli` | come il worker | `esegui_job` in `scripts/_comune.sh` |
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
Il worker lo è fra uno sweep e l'altro; per questo la stima usa una quota di
tempo attivo, e la colonna «massimo» la assume sempre attiva.

Il profilo **Consumption** non ha costi fissi di ambiente. La tariffa di
gestione del piano Dedicated (0,10 $/h) si paga solo con un profilo Dedicated,
un private endpoint sull'ambiente o le finestre di manutenzione pianificata.
Questo template non usa nessuno dei tre.

### Stima mensile: produzione (Italia intera, 312.000 celle)

| Componente | Configurazione | Ipotesi | Tipico | Massimo |
|---|---|---|---:|---:|
| PostgreSQL | D4ds_v5, 4 vCore / 16 GiB | sempre acceso | 309,5 $ | 309,5 $ |
| Storage PostgreSQL | 128 GiB | backup automatici inclusi | 17,5 $ | 17,5 $ |
| Worker | 4 vCPU / 8 GiB, 1 replica | attivo 40 % del tempo | 252 $ | 441 $ |
| API | 1 vCPU / 2 GiB, 1-3 repliche | attiva 20 %, 1 replica | 47 $ | 330 $ (3 repliche sempre attive) |
| Open-Meteo | 2 vCPU / 4 GiB | sync attivi 30 % | 110 $ | 221 $ |
| pg_tileserv | 0,5 vCPU / 1 GiB | quasi sempre inattivo | 16 $ | 110 $ (2 repliche) |
| Proxy + SPA | 2 × 0,25 vCPU / 0,5 GiB | | 20 $ | 138 $ (3 + 2 repliche) |
| Franchigia Container Apps | | | −7,6 $ | −7,6 $ |
| Azure Files | 20-80 GiB in uso + operazioni | senza i dati statici | 10 $ | 25 $ |
| Share di backup (GRS, Cool) | ~7 GB (30 backup da ~200 MB) | | 1 $ | 1 $ |
| Log Analytics | tetto 1 GB/giorno | 10 GB/mese | 15 $ | 75 $ |
| Traffico in uscita | mappa pubblica | < 100 GB/mese | 0 $ | 9 $ |
| DNS privato, VNet | | | 0,5 $ | 0,5 $ |
| **Totale** | | | **≈ 790 $/mese** | **≈ 1.670 $/mese** |

Il «massimo» non è il caso tipico: è il tetto con ogni replica al massimo e
sempre attiva, utile per fissare un budget con allarme (vedi sotto).

### Stima mensile: prova (una o due regioni)

Per provare la migrazione o servire un pilota (`INSTALLAZIONE__REGIONI` con
poche regioni in `app.env`):

| Componente | Configurazione | Tipico |
|---|---|---:|
| PostgreSQL | Burstable B2ms, 2 vCore / 8 GiB, 64 GiB | 125 $ |
| Worker | 2 vCPU / 4 GiB (`LIMEN_AZ_WORKER_CPU=2.0`, `_MEMORY=4Gi`) | 126 $ |
| API, tile, proxy, SPA | come sopra, 1 replica | 85 $ |
| Open-Meteo | come sopra | 110 $ |
| Files, log, rete, franchigia | | 15 $ |
| **Totale** | | **≈ 460 $/mese** |

Il Burstable accumula crediti CPU e li spende negli sweep. Su Italia intera
li esaurisce: lo sweep orario sfora l'ora, e il worker lo segnala con
`job_runs` in ritardo. Per l'Italia intera serve il General Purpose.

### Costi una tantum

| Voce | Costo |
|---|---|
| Ripristino (job 4 vCPU per ~1 ora) | < 1 $ |
| Upload dell'export (traffico in ingresso) | gratis |
| Dati statici (`06-dati-statici.sh`): job fino a 6 h + ~50 GB sulla share | ~3 $ di calcolo + ~3 $/mese di storage |

### Come risparmiare

| Leva | Effetto | Prezzo |
|---|---|---|
| **Istanza riservata** PostgreSQL Ddsv5 | 1 anno: 557 $/vCore, cioè **185,7 $/mese** invece di 309,5 (−40 %). 3 anni: 1.114 $/vCore, cioè **123,8 $/mese** (−60 %) | impegno anticipato |
| Savings plan per il calcolo | sconto sulle vCPU di Container Apps | impegno orario per 1 o 3 anni |
| Worker 2 vCPU / 4 GiB | −126 $ (tipico) | sweep nazionale più lento: verifica che stia nell'ora (`limen jobs`) |
| `LIMEN_AZ_OPENMETEO=false` | −110 $ | **sconsigliato**: l'API pubblica ha un tetto di 10.000 chiamate al giorno, lo sweep lo supera e alluvione e incendio finiscono in «non misurato» su tutta Italia (#142) |
| Tetto dei log a 0,2 GB/giorno | −60 $ al massimo | meno storia per il debug |
| Spegnere un ambiente di prova | `az postgres flexible-server stop` (fino a 7 giorni) e `az containerapp update --min-replicas 0` | lo storage resta a pagamento |

**Budget con allarme**, da impostare subito dopo il deploy:

```sh
az consumption budget create --budget-name limen-mensile --amount 900 \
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

**Sulla macchina da cui lanci gli script** (anche un portatile):

- Azure CLI ≥ 2.60 con l'estensione `containerapp` (la installa
  `00-prerequisiti.sh`) e Bicep (`az bicep install`)
- [AzCopy](https://learn.microsoft.com/azure/storage/common/storage-use-azcopy-v10) v10
- `python3`, `openssl`, `curl`, bash ≥ 3.2
- un account con ruolo **Owner** o **Contributor + User Access Administrator**
  sulla sottoscrizione (il template crea VNet e delega subnet)

**Sul server di origine** (per `01-esporta.sh`): lo stack su (`limen-worker`
in esecuzione) e spazio in `LIMEN_AZ_EXPORT_DIR` per il dump (~200 MB più
`mlruns`).

**Sulla sottoscrizione**: quota di vCore per `Standard_D4ds_v5` (o lo SKU
scelto) in PostgreSQL Flexible nella regione. `00-prerequisiti.sh` controlla
che lo SKU esista nella regione; la quota si vede in «Quotas» del portale.

## Procedura

```sh
cd infra/cloud/azure
cp config.env.example config.env      # sottoscrizione, regione, dimensioni
cp app.env.example app.env            # le chiavi e le variabili del .env di origine che servono
az login

./scripts/00-prerequisiti.sh          # strumenti, login, provider, SKU — non crea niente
./scripts/01-esporta.sh               # SUL SERVER DI ORIGINE: backup in una cartella locale
./scripts/02-infrastruttura.sh        # rete, PostgreSQL, storage, ambiente, job (10-20 min)
./scripts/03-ripristina.sh            # carica il backup e lo ripristina (limen restore)
./scripts/04-avvia.sh                 # le app; aspetta /ready; lega il dominio se c'è
./scripts/05-verifica.sh --dati       # HTTP, worker, Open-Meteo, data-status, jobs
./scripts/06-dati-statici.sh          # facoltativo: vettori ISPRA e tabelle ricaricabili
```

Se `01-esporta.sh` gira su un'altra macchina rispetto agli altri script, copia
`LIMEN_AZ_EXPORT_DIR` così com'è (contiene `backup/<istante>/`).

### Cosa fa ogni passo

**`01-esporta.sh`**: esegue nel worker in funzione lo stesso `limen backup`
del passo notturno, con `BACKUP__BACKEND=filesystem`. Produce lo stesso dump
(`pg_dump --format=custom`), i ruoli, il registry MLflow, `mlruns.tar.gz` e il
`manifest.json` con sha256 e **numero di righe di ogni tabella**. Non ferma
niente e non tocca il bucket `BACKUP__*` del server. Poi `ruoli_azure.py`
adatta `ruoli.sql`. Su Azure l'amministratore non è superuser, quindi lo
script toglie i ruoli che il server gestisce da sé (l'amministratore
`limen`, `postgres`, `azure*`, `pg_*`), gli attributi SUPERUSER, REPLICATION
e BYPASSRLS, e le clausole `GRANTED BY`. Infine riscrive sha256 e byte nel
manifest. L'originale resta come `ruoli.sql.origine`.

**`02-infrastruttura.sh`**: `main.bicep` con `deployApps=false`. Genera e
salva in `.segreti.env` (permessi 600, ignorato da git) la password
dell'amministratore, quella di `limen_tiles` e i token, se `config.env` li
lascia vuoti. Rilanciato, li riusa. Riavvia PostgreSQL una volta, perché
`shared_preload_libraries` lo richiede, e crea sulla share `dati` le
sottocartelle che le app montano.

**`03-ripristina.sh`**: si rifiuta se le app esistono già. Carica l'export
sulla share `backup` con una SAS di due ore. Poi esegue nel job
`limen restore --conferma --chiave backup/<istante>/`: sha256 di ogni file,
ruoli, `pg_restore --clean --no-owner`, conteggio delle righe contro il
manifest, `ensure_partitions()` e `refresh_latest_risk()`. Un ripristino
incompleto esce con errore, mai con «fatto».

**`04-avvia.sh`**: `main.bicep` con `deployApps=true`. Al boot l'API applica
le migrazioni più nuove del backup (con lo stesso tag non ce ne sono) e crea
il database `mlflow` se manca; il worker le aspetta. Con `LIMEN_AZ_DOMINIO`
stampa i record DNS da creare (CNAME verso l'FQDN dell'ingress, TXT
`asuid.<dominio>`) e, quando risolvono, lega il dominio con un certificato
gestito, rinnovato da Azure.

**`05-verifica.sh`**: `/health`, `/ready`, la SPA, `/api/status/jobs`,
`/tiles/index.json`. Controlla anche che il worker abbia **una** replica in
esecuzione e che Open-Meteo dia valori per precipitazione e umidità del suolo.
Con `--dati`, nel job, esegue `limen data-status` e `limen jobs`.

**Cosa si riempie da solo, e quando** (come su un host nuovo): la mappa al
primo sweep orario, entro l'ora; la previsione per cella alle 02, 08, 14 e
20:20 UTC; Open-Meteo entro un'ora dal primo sync. La catena FWI e i
riferimenti GloFAS arrivano già assestati dal backup.

### Passare il traffico

1. Lascia l'origine accesa e verifica Azure con `05-verifica.sh --dati`.
2. Ferma il worker dell'origine (`docker stop limen-worker`): da qui in poi
   lo stato cambia solo su Azure.
3. Rifai l'export e il ripristino se fra il primo export e lo stop è passato
   tempo utile (eventi verificati, allerte): vedi «Rifare il ripristino».
4. Sposta il DNS del dominio sull'ingress di Azure (`04-avvia.sh` con
   `LIMEN_AZ_DOMINIO`).

### Rifare il ripristino

`03-ripristina.sh` non sovrascrive un database con le app attaccate. Per
rifarlo:

```sh
for a in api worker mcp tiles; do
  az containerapp delete -n "${LIMEN_AZ_NOME:-limen}-$a" -g "$AZ_RESOURCE_GROUP" --yes 2>/dev/null
done
./scripts/03-ripristina.sh backup/<istante>/
./scripts/04-avvia.sh
```

Il database viene ricreato oggetto per oggetto (`pg_restore --clean`). Se è a
una migrazione diversa da quella del backup, `limen restore` si rifiuta.
Allora ricrea il database: `az postgres flexible-server db delete` e poi
`02-infrastruttura.sh`.

## Invarianti: come restano veri

| Invariante (CLAUDE.md) | Su Azure |
|---|---|
| No cloud SDK / `ObjectStore` solo via factory | nessun cambio al codice: `OBJECT_STORE__BACKEND=filesystem` su una share SMB montata |
| PostgreSQL 16 + PostGIS, `asyncpg`, migrazioni a checksum | stesso server major, stesse estensioni; le migrazioni le applica l'API come nel compose |
| APScheduler **nel worker**, una replica | `limen-worker` con `minReplicas = maxReplicas = 1`; `SCHEDULER__ENABLED=false` nell'API |
| `pg_cron` opzionale | abilitato (`azure.extensions`, `shared_preload_libraries`, `cron.database_name=limen`); i job restano in APScheduler |
| Porte pubblicate solo sul loopback, esposizione via reverse proxy su 443 | un solo ingresso esterno (`limen-proxy`, HTTPS); tutte le altre app hanno ingress interno; PostgreSQL senza IP pubblico |
| Backup notturno fuori dal server | share su uno storage account **separato** e **GRS**; in più i backup automatici di PostgreSQL (PITR, 14 giorni) |
| «Non misurato» ≠ «nessun pericolo» / Open-Meteo propria | Open-Meteo self-hosted di default; senza, il degrado resta visibile come grigio, mai come zero |
| Un solo endpoint di inferenza (LiteLLM) | il gateway **non** è portato (vedi sotto): i racconti tornano al testo deterministico, mappa e allerte non dipendono da un LLM |
| Nessuna autenticazione utente | nessuna aggiunta: Entra ID / Easy Auth **non** si attivano sull'ingress |
| Attribuzione Copernicus | la SPA è la stessa immagine: l'attribuzione resta |

## Cosa non viene portato

| Cosa | Perché | Se serve |
|---|---|---|
| Gateway LLM (LiteLLM + llama-swap) | niente GPU nel profilo Consumption; il gateway è un sistema a parte | `ANTHROPIC_API_KEY` in `app.env` (ruoli su Claude, sotto `LLM__ANTHROPIC_BUDGET_MENSILE_USD`), oppure LiteLLM come Container App in più con `LLM__LLAMACPP_BASE_URL` |
| GeoServer e il suo PostGIS | opzionale anche nel compose (`LIMEN_GEOSERVER=1`); i vettori stanno nel database di Limen dal #426 | — |
| Rete sensori (MQTT, `/sensori/v2/*`, CA) | ha una sua CA e un broker TCP, che Container Apps espone solo con ingress TCP dedicato | resta sul server di origine, o un passo dedicato |
| Archivio radar locale (~51 GB) | escluso anche dal backup | `azcopy` della cartella su `dati`, poi `RADAR_ARCHIVE__CARTELLA` in `app.env` |
| Raster dei dati statici (~47 GB) | i fattori per cella sono già nel dump | `06-dati-statici.sh` li riscarica se vuoi ricalcolare |
| Laboratorio (`limen-lab`) | coda di misure, non serve la mappa | job manuale `limen-cli` con `limen lab …` |
| Archivio Open-Meteo (ERA5-Land, 5 anni) | pesante, serve solo a backtest e backfill FWI | `OPENMETEO__ARCHIVE_URL` vuota usa l'API pubblica |
| Knowledge graph | sidecar di un altro repository, «advisory only» | `KG__ENABLED` e `KG__BASE_URL` in `app.env` |

## Operazioni ricorrenti

```sh
# un comando limen qualunque (stessi env e volumi del worker); in una bash a
# parte, perché _comune.sh imposta `set -euo pipefail`
bash -c '. scripts/_comune.sh && carica_config && esegui_job "limen jobs"'

# log
az containerapp logs show -n limen-worker -g "$AZ_RESOURCE_GROUP" --follow
az containerapp job execution list -n limen-cli -g "$AZ_RESOURCE_GROUP" -o table

# aggiornare Limen: nuovo tag in config.env, poi
./scripts/04-avvia.sh                 # nuove revisioni; l'API migra al boot

# tornare indietro: il tag di prima in config.env, poi 04-avvia.sh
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
| `limen restore` si ferma su `ruoli: …` | un attributo o un ruolo che Azure rifiuta e che `ruoli_azure.py` non conosce | togli la riga da `ruoli.sql` nella cartella dell'export, rilancia `ruoli_azure.py` su quella cartella (ricalcola lo sha256) e poi `03-ripristina.sh` |
| `pg_restore: … extension "…" is not allow-listed` | estensione nuova non in `azure.extensions` | aggiungila al parametro `pgExt` in `main.bicep`, rilancia `02-infrastruttura.sh` |
| `CREATE EXTENSION pg_cron` fallisce | riavvio dopo `shared_preload_libraries` non avvenuto | `az postgres flexible-server restart`; pg_cron resta comunque opzionale |
| un container si ferma su `subPath … not found` | sottocartella della share mancante | rilancia `02-infrastruttura.sh` (le ricrea) |
| Open-Meteo vuoto la prima ora | i sync stanno scaricando | aspetta; `05-verifica.sh` ripete il controllo |
| Open-Meteo lento o con errori di I/O | file mappati in memoria su SMB | sposta la share `openmeteo` su Azure Files **Premium** (FileStorage, ~0,16 $/GiB provisionato) |
| `/api/*` risponde 404 dal proxy | l'ingress interno instrada per `Host` | il `Caddyfile` imposta `Host {upstream_hostport}`: controlla che il nome dell'app sia `${LIMEN_AZ_NOME}-api` |
| lo sweep orario sfora l'ora | worker o database sottodimensionati | `limen jobs` per la durata; worker a 4 vCPU e database General Purpose |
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
    ├── _comune.sh          config, segreti, deploy, esegui_job
    ├── 00-prerequisiti.sh
    ├── 01-esporta.sh       sul server di origine
    ├── ruoli_azure.py      adatta ruoli.sql a un amministratore non superuser
    ├── 02-infrastruttura.sh
    ├── 03-ripristina.sh
    ├── 04-avvia.sh
    ├── 05-verifica.sh
    ├── 06-dati-statici.sh  facoltativo
    └── 99-elimina.sh
```

`config.env`, `app.env` e `.segreti.env` sono ignorati da git: contengono le
password del database e le chiavi delle sorgenti. **Tieni una copia di
`.segreti.env` fuori dalla macchina**: senza, il database si raggiunge solo
reimpostando la password dal portale.
