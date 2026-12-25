# Pubblicazione online su una VPS

Questo documento copre la sezione «Pubblicazione online» dell'epica
[#618](https://github.com/agent-engineering-studio/limen/issues/618): spostare
Limen dal server attuale a una VPS con un dominio pubblico. Redatto l'11
dicembre 2026 da quello che il repository contiene a quella data. I prezzi non
sono qui: li dà il preventivo, e finché non c'è si scrive «da chiedere».

Il target non cambia: **una VPS e Docker, nessun cloud provider** (niente AWS,
Azure, GCP), il compose invariato, le porte pubblicate solo sul loopback e
l'ingresso pubblico da Caddy su 443 (`CLAUDE.md`, «Deployment context» e
«Published ports bind to loopback»).

## Stato in breve

| Voce di #618 | Stato | Chi | Sezione |
|---|---|---|---|
| Preventivo Aruba: VPS, disco aggiuntivo, Object Storage per `BACKUP__*` | da fare | curatore | [1](#1-preventivo-aruba) |
| `nuovo_host.sh --controlla` sulla VPS: fsync ≤ 20 ms | da fare, a VPS attiva | curatore (o chi ha l'accesso) | [2](#2-prova-del-disco) |
| Ripristino dal backup sulla VPS (`--ripristina`), chiude anche la prova su macchina pulita della #307 | da fare, dopo 1 e 2 | curatore | [3](#3-ripristino-dal-backup) |
| Gateway LiteLLM senza GPU, ruoli locali su Claude Haiku entro 10 $, ruolo `embed` | config pronta, due correzioni e una decisione | curatore (decisione), PR per le correzioni | [4](#4-gateway-llm-senza-gpu) |
| Dominio, Caddy con Let's Encrypt, una settimana in parallelo, spegnimento del server attuale | da fare | curatore | [5](#5-dominio-e-certificati), [6](#6-una-settimana-in-parallelo), [7](#7-passaggio-cutover), [8](#8-ritorno-indietro-rollback) |
| HSTS solo su un dominio vero | **fatto**, PR #736 (commit `bde4e52`, 27/11/2026) | — | [5](#5-dominio-e-certificati) |

Già pronto nel repository, e da non rifare:

- `scripts/nuovo_host.sh` con `--controlla`, `--ripristina`, `--da-zero`,
  `--solo-stack` (#306, epica #308);
- il backup notturno dello stato su un bucket S3-compatibile (`BACKUP__*`,
  #304), `limen backup`, `limen backup list`, `limen restore` (`docs/manual.md`, «Operations»);
- Caddy nel compose (profilo `proxy`, servizio `limen-proxy`, immagine
  `caddy:2.8.4`): con `LIMEN_DOMINIO` impostato `make up` lo avvia e prende
  il certificato da solo (#306);
- il gateway senza GPU: `docker-compose.inference.yml` con
  `infra/inference/litellm.cpu.yaml` (#306);
- la prova su macchina pulita del 26/10/2026 in forma `--da-zero` (commento
  sulla #307): 17 min 35 s fino alla verifica, fsync misurato 8,5 ms. Restava
  la prova di **ripristino**, che è il passo 3 qui.

## 1. Preventivo Aruba

L'analisi del 25/11/2026 nell'epica stima una sola VPS Aruba con il compose
invariato a ~35–45 € al mese. È una stima, non un preventivo: le cifre vere le
dà Aruba.

Da chiedere, voce per voce:

| Voce | Richiesta | Perché |
|---|---|---|
| VPS | 8 vCPU, 16 GB di RAM, 160 GB NVMe, Linux x86_64 | Le immagini di Limen sono `linux/amd64` (`docs/manual.md`, «Images»). |
| Disco aggiuntivo per i dati | taglia da decidere con la tabella sotto | `DATA_ROOT` e, se si vuole, il cluster Postgres (`LIMEN_PGDATA_DIR`). |
| Object Storage S3-compatibile | un bucket per `BACKUP__*` | Il backup fuori dal server (#304, #490). `env/backup.env.example` propone già `BACKUP__ENDPOINT_URL=https://r3-it.storage.cloud.it`: verificare sulla console Aruba che sia l'endpoint del bucket comprato. |
| Traffico in uscita | se è compreso o a consumo, e la soglia | Il traffico della mappa non è misurato (#492, sezione «Costo di esercizio» in [esercizio-e-comunita.md](./esercizio-e-comunita.md)). |
| IPv4 pubblico, porte 80 e 443 aperte | sì | Let's Encrypt (sfida HTTP) e l'ingresso pubblico. |
| Snapshot della VPS | se esistono e quanto costano | Un punto di ritorno prima del cutover, in aggiunta al backup. |
| Sede dei dati | data center in Italia o in UE | Coerenza con la scelta «dati in UE» (vedi [ADR 0002](./adr/0002-account-e-contributi.md)). |

### Quanto spazio serve

Misure dell'11/10/2026 sul server attuale (`docs/analisi-costi-cloud.md`, §1),
più quelle successive citate:

| Cosa | Misura | Dove sta |
|---|---|---|
| Database `limen` | 39 GB | volume `limen-pgdata` o `LIMEN_PGDATA_DIR` |
| Database `gis` di GeoServer | 4,5 GB | solo con `LIMEN_GEOSERVER=1` (opzionale dalla #426) |
| Dati statici (DTM 5 m, CORINE, carta geolitologica) | ~47 GB | `DATA_ROOT` |
| Open-Meteo proprio | 10,9 GB (ADR 0001) | volume del profilo `meteo` |
| Archivio radar IT-DPC-SRI | ~51 GB | `uv run dpc-radar init "$DATA_ROOT/dpc-radar" --history`, solo per il backtest: si può lasciare fuori |
| Backup dello stato | 202 MB per backup, retention 30 giorni (`docs/manual.md`, «Backup and restore») | bucket `BACKUP__*`, non la VPS |

Il server attuale ha 423 GB di modelli in `/srv/models`, ma senza GPU i modelli
generativi non servono: resta solo quello dell'embedding (~600 MB, se si tiene
il ruolo `embed`, sezione 4).

Somma senza radar e senza GeoServer: circa 97 GB, più il sistema, le immagini
Docker e la crescita delle tabelle calde. Sui 160 GB della VPS ci sta, ma con
poco margine: la taglia del disco aggiuntivo la decide il curatore dopo il
preventivo. **Da misurare sulla VPS**: lo spazio delle immagini Docker e la
crescita settimanale del database (`limen data-status`, `df -h`).

La RAM misurata l'11/10 era ~10 GB in uso con GeoServer (1,6 GB) acceso, e la
stessa analisi dimensionava 8 vCPU / 32 GB per lo stack completo. Con 16 GB
GeoServer resta spento (è il default dalla #426) e Postgres va tenuto
d'occhio: **da misurare** nella settimana in parallelo con `docker stats`.

**Chi decide:** il curatore, sul preventivo. **Go:** preventivo scritto con le
voci sopra, bucket Object Storage compreso.

## 2. Prova del disco

Il go/no-go è `nuovo_host.sh --controlla`.

Sulla VPS, come utente di deploy, con Docker e il plugin compose v2:

```bash
git clone https://github.com/agent-engineering-studio/limen.git
cd limen
cp .env.example .env
# nel .env, almeno: DATA_ROOT=/percorso/assoluto (sul disco dati)
./scripts/nuovo_host.sh --controlla
```

`--controlla` non modifica niente: controlla Docker e compose, che `DATA_ROOT`
sia assoluta, lo spazio libero (`NUOVO_HOST_DISCO_GB`, default 50 GB) e la
latenza di una scrittura sincrona con `pg_test_fsync` (metodo `fdatasync`)
sul disco dei volumi Docker.

**Go:** lo script esce con «prerequisiti a posto» e una latenza **≤ 20 ms**
(`NUOVO_HOST_FSYNC_MS_MAX`). Il 26/10/2026 la prova su macchina pulita ha
misurato 8,5 ms.
**No-go:** sopra 20 ms lo script si ferma. Il 15/10/2026 un disco a ~1 s per
fsync ha mandato in timeout l'initdb e ogni test d'integrazione: non si alza la
soglia per farlo passare, si chiede ad Aruba un disco diverso.

Attenzione: lo script misura il disco **dei volumi Docker** (`/var/lib/docker`).
Se Postgres va sul disco aggiuntivo (`LIMEN_PGDATA_DIR`), quel disco va
misurato a parte, con la stessa immagine:

```bash
mkdir -p /percorso/disco-dati/prova-fsync
docker run --rm -v /percorso/disco-dati/prova-fsync:/p postgis/postgis:16-3.5 \
  pg_test_fsync -f /p/t -s 1
rm -rf /percorso/disco-dati/prova-fsync
```

La riga `fdatasync` dà i microsecondi per operazione: stessa soglia, 20 ms.

## 3. Ripristino dal backup

Il ripristino è `nuovo_host.sh --ripristina`.

È la prova che manca alla #307 (chiusa, con il ripristino rimasto aperto nel
suo ultimo commento) e il modo in cui la VPS riceve lo stato del server
attuale.

### Prima: il backup deve essere raggiungibile dalla VPS

Oggi il backup notturno finisce sul MinIO della stessa macchina (#490). La VPS
non lo vede. Due strade:

- **A (consigliata): Object Storage Aruba.** Sul server attuale si cambiano le
  `BACKUP__*` verso il bucket Aruba, si lancia `docker exec limen-core limen backup` e si
  controlla con `docker exec limen-core limen backup list`. Sulla VPS si mettono le stesse `BACKUP__*`. È anche la
  chiusura della #490 (backup fuori dal server).
- **B: copia della cartella del MinIO.** Si copia `LIMEN_BACKUP_DIR` sulla VPS
  (per esempio con `rsync` via SSH), si mettono sulla VPS le stesse
  `LIMEN_MINIO_ROOT_*` e `BACKUP__*` e si avvia il MinIO locale (`docker-compose.backup.yml`, profilo `backup`:
  `docs/manual.md`, «Operations») prima del ripristino. Funziona, ma lascia il backup fuori sede solo per il tempo della
  copia.

Le variabili, da `env/backup.env.example` (i valori segreti li dà la console Aruba e non
entrano mai nel repository):

```dotenv
BACKUP__BUCKET=limen-backup
BACKUP__PREFIX=limen
BACKUP__ENDPOINT_URL=https://r3-it.storage.cloud.it   # da verificare sulla console
BACKUP__REGION=
BACKUP__ACCESS_KEY_ID=...        # segreto
BACKUP__SECRET_ACCESS_KEY=...    # segreto
BACKUP__PASSPHRASE_CA=...        # solo con la rete dei sensori; tenerne una copia fuori dal server
```

### Il ripristino

```bash
# sulla VPS, con il .env completo (DATA_ROOT, BACKUP__*, LIMEN_IMAGE_PREFIX/TAG)
./scripts/nuovo_host.sh --ripristina
```

Lo script rifà i controlli del passo 2, genera i segreti mancanti
(`DB__TILES_PASSWORD`, `DB__LAB_PASSWORD`, `DB__LAB_AGENTS_PASSWORD`,
`INSTALLAZIONE__TOKEN`), chiede `PUBBLICO__URL`, crea le cartelle sotto
`DATA_ROOT`, poi `scripts/stack.sh db`, il ripristino (`limen restore --confirm`), la CA
dei sensori se serve, `make up`, `scripts/load_static_data.sh`, e verifica con `limen data-status`
e `limen jobs`.

Il backup tiene lo **stato** (~2 GB su 31, il resto si ricostruisce): eventi
verificati, campioni di addestramento, dati dei sensori, narrative, allerte,
catena FWI, riferimenti GloFAS. Le tabelle derivate arrivano solo con lo
schema e si riempiono con `scripts/load_static_data.sh` e con il primo sweep orario.
`scripts/load_static_data.sh` sulla VPS scarica le sorgenti (DTM, CORINE, ISPRA: ore la
prima volta): in alternativa, `limen static-snapshot export` sul server
attuale e `limen static-snapshot import` sulla VPS (`docs/manual.md`, «Static data»).

### Go/no-go

**Go**, tutto insieme:

- `nuovo_host.sh --ripristina` esce con 0;
- `limen restore` non rifiuta (rifiuta se manca anche una riga promessa dal
  `manifest.json`, o se la migrazione del database è diversa da quella del
  backup);
- `docker exec limen-core limen data-status` riporta gli stessi strati del
  server attuale (confronto a mano delle due uscite);
- `docker exec limen-core limen jobs` mostra lo sweep orario riuscito entro
  l'ora, e la mappa colora celle «misurate»;
- i conteggi delle tabelle di stato (per esempio `verifiche_eventi`,
  `landslide_events`, `fwi_state`) coincidono con il `manifest.json` del
  backup usato.

**No-go:** qualunque rifiuto di `limen restore`, o uno sweep che lascia le
celle «non misurate» per un'ora intera. Si corregge e si rilancia: lo script è
rieseguibile.

Quando il go c'è: commento sulla #307 con data, durata dei passi, chiave del
backup usato, e una riga qui.

## 4. Gateway LLM senza GPU

Senza GPU, il compose dell'inferenza con
`LIMEN_LITELLM_CONFIG=../inference/litellm.cpu.yaml` avvia LiteLLM con
`infra/inference/litellm.cpu.yaml` e l'embedding su CPU. I nomi dei modelli
restano quelli della versione con GPU, quindi `LLM__MODELS__*` non cambia.

```bash
cp infra/inference/secrets.env.example infra/inference/secrets.env   # chiavi: mai nel repo
LIMEN_LITELLM_CONFIG=../inference/litellm.cpu.yaml \
  docker compose $(scripts/env.sh args) -f infra/docker/docker-compose.inference.yml up -d
curl -s http://127.0.0.1:8091/v1/models   # i nomi che il gateway espone
```

Nel compose dell'inferenza le porte sono sul loopback (`LIMEN_LITELLM_BIND`,
default `127.0.0.1`) e il gateway entra nella rete `limen_default`: dai
container `LLM__LLAMACPP_BASE_URL=http://litellm:4000`, mai `127.0.0.1`.

### Due correzioni prima di accenderlo

1. **Il tetto non vede `fast`, `chat`, `extract`.** Il controllo prima di ogni
   chiamata (`agents/llm_factory/budget.py`) considera a pagamento solo i nomi
   di `LLM__ANTHROPIC_MODELLI_GATEWAY`, che per default sono `fast-cloud` e
   `quality-cloud`. Con la configurazione senza GPU anche `fast`, `chat` ed
   `extract` vanno a Claude. Nel `.env` della VPS:

   ```dotenv
   LLM__ANTHROPIC_MODELLI_GATEWAY='["fast","chat","extract","fast-cloud","quality-cloud"]'
   LLM__ANTHROPIC_BUDGET_MENSILE_USD=10
   ```

   Lo stesso valore è nell'intestazione di `litellm.cpu.yaml` e in
   `env/ai.env.example` (riga «Profilo CPU»), e `tests/unit/test_gateway_budget.py`
   lo confronta con i ruoli che il file manda a Claude. Se la riga manca, il
   client del gateway mette nel tetto ogni nome dalla sua prima risposta di
   Claude, per il resto del processo, e scrive `llm.budget.nome_non_dichiarato`
   nel log: è una rete, non la correzione — le chiamate partite prima di
   quella risposta, e le sonde di `limen llm-check --capabilities`, sfuggono.
   Il `max_budget: 50` di LiteLLM non è applicato (il gateway non ha un
   database): l'unico tetto è quello di Limen.
2. **`chat` va su Sonnet, non su Haiku.** In `litellm.cpu.yaml` `chat` e
   `quality-cloud` puntano a `claude-sonnet-5-5`; `fast`, `extract` e
   `fast-cloud` a `claude-haiku-5-5`. I ruoli che usano `chat` sono planner e
   decisore del laboratorio (`LLM__MODELS__PLANNER=chat`,
   `LLM__MODELS__DECIDER=chat` in `env/ai.env.example`). Per stare su Haiku come
   chiede la voce di #618, una PR cambia `chat` in `anthropic/claude-haiku-5-5`
   nel file della versione senza GPU, oppure il `.env` della VPS dichiara i
   due ruoli su `fast`. Quale delle due la sceglie il curatore; la prima vale
   per ogni installazione senza GPU.

### Il ruolo `embed`: decisione del curatore

Nessun codice di Limen chiede `embed`. Lo usa solo il sidecar del grafo di
conoscenza (KG), che gira dal suo repository ed è spento di default
(`KG__ENABLED=false`); il suo indice vettoriale è dimensionato sulla larghezza
del modello (1024 per Qwen3-Embedding-0.6B, `docs/inference.md`).

| Opzione | Cosa comporta | Rischio |
|---|---|---|
| **A. Locale su CPU** (com'è in `litellm.cpu.yaml`) | `llama-embed` con ~600 MB di modello in `LIMEN_MODELS_DIR/gguf`; nessun costo a chiamata | RAM e CPU della VPS: **da misurare** con il KG acceso |
| **B. Togliere `embed` dalla VPS** | KG spento finché serve; il compose su CPU avvia comunque `llama-embed` (dipendenza del gateway nel compose), quindi serve una piccola PR o un override | Nessuno sui punteggi: il KG aggiunge solo citazioni al briefing |
| **C. Embedding a consumo da un fornitore** | Nessun modello sulla VPS | Cambiare modello vuol dire ricostruire l'indice del KG; un fornitore extra-UE pesa sulla scelta «dati in UE»; i fornitori AWS/Azure/GCP sono esclusi dalla regola «niente cloud provider» |

Raccomandazione del documento, non decisione: **A** se il KG si accende entro
la pubblicazione, **B** altrimenti.

### Go/no-go del gateway

**Go:** `curl -s http://127.0.0.1:8091/v1/models` elenca `fast`, `chat`, `extract`, `embed` (se
tenuto), `fast-cloud`, `quality-cloud`; `docker exec limen-lab-agents limen
llm-spend` mostra la spesa del mese contro il tetto; una narrativa compare in
`#/regioni` dopo il primo `briefing_enrichment`.
**No-go:** una chiamata a Claude che non lascia una riga in `spesa_llm`. Senza
modello la mappa e le allerte non cambiano: i testi tornano deterministici.

## 5. Dominio e certificati

1. Il curatore sceglie il dominio e punta il record DNS `A` (e `AAAA` se c'è
   IPv6) all'IP della VPS. **Da decidere**: il nome definitivo e, per la
   settimana in parallelo, un sottodominio temporaneo.
2. Nel `.env` della VPS:

   ```dotenv
   LIMEN_DOMINIO=<dominio>
   LIMEN_PROXY_BIND=0.0.0.0
   PUBBLICO__URL=https://<dominio>
   A2A_PUBLIC_URL=https://<dominio>
   ```

3. `make up`: con `LIMEN_DOMINIO` il profilo `proxy` avvia Caddy su 80 e 443,
   che prende e rinnova il certificato Let's Encrypt da solo. Le rotte sono
   quelle di `infra/nginx/limen.conf.template` (API, tile, SPA, ingresso dei
   sensori), scritte nel compose (`infra/docker/docker-compose.frontend.yml`,
   `configs.caddyfile`).
4. Firewall dell'host: aperte solo 22, 80, 443 (più 8883 se la rete dei
   sensori è pubblica). Docker scavalca ufw: per questo ogni altra porta del
   compose è legata al loopback con una `LIMEN_*_BIND`, e
   `tests/unit/test_compose_porte.py` fallisce se un compose pubblica una
   porta senza indirizzo esplicito. Caddy è l'unico servizio che pubblica su
   tutte le interfacce.

**HSTS (PR #736).** Caddy manda `Strict-Transport-Security: max-age=31536000`
solo a un nome vero, mai a `localhost` o `127.0.0.1` (Safari applicava HSTS a
ogni porta locale). Due conseguenze per la pubblicazione:

- dopo la prima visita in https un browser non torna in http su quel nome per
  un anno: il dominio non si può più servire in chiaro, nemmeno durante un
  rollback (il rollback resta in https, sezione 8);
- l'header non ha `includeSubDomains`: il sottodominio temporaneo e il dominio
  definitivo non si influenzano.

**Go:** `curl -sI https://<dominio>/health` dà 200 con un certificato
Let's Encrypt valido; `https://<dominio>/` apre la mappa e le tile arrivano.

## 6. Una settimana in parallelo

La VPS gira accanto al server attuale per sette giorni, sul sottodominio
temporaneo. Due istanze con la stessa configurazione farebbero tutto due volte:
quello che segue è la lista di ciò che sulla VPS va **spento o separato** in
quella settimana.

| Cosa | Rischio se resta acceso | Impostazione sulla VPS |
|---|---|---|
| Canali di allerta | Ogni allerta parte due volte (le deduche sono per database) | `NOTIFICATIONS__ENABLED_CHANNELS=[]` |
| Bot Telegram delle iscrizioni | Due processi in long polling sullo stesso token vanno in conflitto, e gli iscritti ricevono doppio | `NOTIFICATIONS__TELEGRAM__SUBSCRIPTIONS__ENABLED=false` |
| Backup | Due istanze che scrivono e potano lo stesso prefisso | un `BACKUP__PREFIX` diverso, per esempio `limen-vps` |
| Spesa Claude | Il tetto è per database: due istanze arrivano al doppio | `LLM__ANTHROPIC_BUDGET_MENSILE_USD` basso sulla VPS (cifra da decidere), oppure gateway non avviato |
| Laboratorio che cambia parametri | Due decisori su due database divergono | `LAB__APPLY=false` sulla VPS (è il default) |
| Quote delle API esterne | Le fonti con quota (Open-Meteo pubblico, EWDS, FIRMS) contate due volte | profilo meteo `autonomous` anche sulla VPS (`scripts/weather_profile.sh autonomous`); controllare le quote con le chiavi condivise |

Ogni giorno della settimana si confrontano le due istanze:

- `limen jobs` su entrambe: nessun job fallito sulla VPS che sul server
  attuale riesce;
- la stessa cella in `GET /api/situation/cell/{cell_id}` sulle due: classe
  uguale, oppure una differenza spiegata (ora dello sweep, dati statici
  ricaricati);
- tempi dello sweep e `docker stats` sulla VPS: RAM sotto i 16 GB senza swap;
- un backup notturno riuscito sul nuovo prefisso (`limen backup list`).

**Go per il cutover:** sette giorni senza job falliti in più, sweep entro l'ora,
nessuna pressione di memoria, backup ogni notte.

## 7. Passaggio (cutover)

In un'ora calma (nessuna regione in classe Alta o Molto alta), perché le
allerte passano di macchina.

1. Sul server attuale: `docker exec limen-core limen backup`, poi
   `docker exec limen-core limen backup list` e annotare la chiave.
2. Sul server attuale fermare chi scrive: `docker stop limen-lab-updater
   limen-lab limen-lab-api limen-lab-agents limen-core` (la mappa resta
   servita dall'API in sola lettura).
3. Sulla VPS: `scripts/stack.sh compose stop api core mcp pg_tileserv`,
   `scripts/stack.sh compose run --rm --no-deps core limen restore --confirm --key <chiave del punto 1>`,
   poi `make up`.
4. Nel `.env` della VPS, togliere le impostazioni della settimana in parallelo:
   canali di allerta, iscrizioni Telegram, `BACKUP__PREFIX` di produzione,
   tetto Claude a 10 $. Poi `LIMEN_DOMINIO` e `PUBBLICO__URL` sul dominio
   definitivo, e `make up`.
5. DNS del dominio definitivo verso la VPS. Caddy prende il certificato al
   primo accesso.
6. Verifica: `/health` 200, `limen jobs` con uno sweep riuscito dopo il
   passaggio, una cella colorata, `limen backup` riuscito.
7. Il server attuale resta **fermo ma intatto** per il periodo del rollback
   (durata da decidere; almeno fino al primo backup notturno riuscito sulla
   VPS).
8. Spegnimento del server attuale: dopo il periodo del rollback, con un ultimo
   backup archiviato e la disdetta (decisione del curatore).

## 8. Ritorno indietro (rollback)

Fino allo spegnimento, il server attuale è il rollback.

1. Sulla VPS: `docker exec limen-core limen backup` (si conserva quello che è successo dopo il
   cutover), poi fermare `core`, `lab`, `lab-api`, `lab-agents`.
2. Sul server attuale: il ripristino (`scripts/stack.sh compose run --rm --no-deps core limen restore --confirm --key <backup della VPS>`,
   con API e core fermi)
   se la migrazione è la stessa, altrimenti si riparte dallo stato di prima
   del cutover, accettando di perdere ciò che la VPS ha scritto.
3. DNS indietro. Il sito resta in https per via di HSTS: il server attuale
   deve servire il dominio con un certificato valido (Caddy con lo stesso
   `LIMEN_DOMINIO`, o l'nginx dell'host con `infra/nginx/attiva-limen.sh`).
4. `make up` sul server attuale e verifica come al passo 6 del cutover.

## Rischi

- **RAM**: 16 GB contro i 32 dimensionati per lo stack completo l'11/10. Senza
  GeoServer e senza modelli locali dovrebbe bastare, ma è da misurare.
- **Disco**: ~97 GB di dati più crescita sui 160 GB; il disco aggiuntivo va
  dimensionato prima di scaricare il DTM.
- **Disco lento**: il go/no-go del passo 2 lo ferma prima che costi.
- **Doppio invio** nella settimana in parallelo: tabella del passo 6.
- **Tetto Claude per database**: due istanze, due tetti.
- **HSTS**: niente ritorno a http sul dominio pubblico.
- **Unico curatore**: ogni passo qui richiede l'accesso del curatore (#514,
  decisione del 13/11/2026: per ora il progetto dipende solo da lui).

## Collegamenti

- `scripts/nuovo_host.sh`, `Makefile` (`up`, `up-stack`, `db-up`, `backup`,
  `backup-up`, `restore`, `inference-up-cpu`, `deploy`)
- [deployment.md](./deployment.md), [runbook.md](./runbook.md),
  [inference.md](./inference.md), [HANDOFF.md](./HANDOFF.md)
- [analisi-costi-cloud.md](./analisi-costi-cloud.md) (footprint misurato)
- [manual.md](./manual.md): «Installing on a server», «Backup and restore», «Reverse proxy
  and certificates», «Published ports: Docker bypasses ufw»
- Issue: #618, #307, #308, #304, #306, #490, #492, #736
