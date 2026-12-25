# Deployment

> Due target documentati, **codice identico**: dev/test su Neon,
> demo / produzione su **VPS self-hosted + Docker**. Cambiare
> ambiente modifica solo le variabili d'ambiente, mai il sorgente.
> Nessun cloud provider è supportato (no AWS/Azure/GCP).

## Un server nuovo

`./scripts/nuovo_host.sh --controlla | --ripristina | --da-zero` (#306): sull'host
solo Docker, il repository e il `.env`. Prerequisiti (Docker, spazio, latenza
di fsync del disco dei volumi), cartelle sotto `DATA_ROOT`, poi il
ripristino dal backup notturno o uno stack nuovo. Dettagli in `docs/manual.md`,
«Installing on a new server» e «Backup and restore».

## Variabili d'ambiente comuni

| Variabile | Note |
|---|---|
| `DB__CONNECTION_STRING` | DSN PostgreSQL; aggiungi `?sslmode=require` per Neon. |
| `DB__POOL_MIN_SIZE` / `DB__POOL_MAX_SIZE` | Pool asyncpg. Default 2 / 20. |
| `OBJECT_STORE__BACKEND` | `filesystem` (default) oppure `s3`. |
| `OBJECT_STORE__ROOT` | Root del filesystem (solo `filesystem`). |
| `OBJECT_STORE__BUCKET` / `__PREFIX` / `__REGION` / `__ENDPOINT_URL` / `__ACCESS_KEY_ID` / `__SECRET_ACCESS_KEY` | S3-compatibile (MinIO / R2 / B2). |
| `SCHEDULER__CACHE_CLEANUP` | `apscheduler` (funziona su Neon) oppure `pg_cron`. |
| `API__HOST` / `API__PORT` | Bind uvicorn. Default `0.0.0.0:8080`. |
| `API__CORS_ORIGINS` | Array JSON; restringi in produzione. |
| `API__PG_TILESERV_URL` | Destinazione del proxy `/api/tiles`. |
| `API__OTEL_OTLP_ENDPOINT` | OTLP/HTTP. Punta al container di observability. |
| `LLM__PROVIDER` | Override opzionale: `anthropic` / `openai` / `foundry` / `ollama` / `llamacpp`. |
| `LLM__LLAMACPP_BASE_URL` | Server llama.cpp/llama-swap self-hosted. Default `http://127.0.0.1:8080`. |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `FOUNDRY_*` / `AZURE_AI_*` / `ANTHROPIC_FOUNDRY_*` | Credenziali provider. Precedenza del resolver: Anthropic → OpenAI → Foundry → llama.cpp. Impostare `ANTHROPIC_API_KEY` *è* la configurazione che attiva Claude. |
| `LLM__FEDELTA_ANTHROPIC_API_KEY` | Chiave Anthropic del solo revisore serale (`limen-fedelta-racconti`). Vince su `ANTHROPIC_API_KEY`, che resta il ripiego; il resolver non la legge, quindi gli altri ruoli restano sul motore locale. Vedi [`inference.md`](./inference.md). |
| `LLM__OLLAMA_BASE_URL` | LLM locale di fallback, default `http://localhost:11434`. |
| `NOTIFICATIONS__ENABLED_CHANNELS` | Array JSON, es. `["mqtt","email"]`. |
| `NOTIFICATIONS__TELEGRAM__*` / `__MQTT__*` / `__EMAIL__*` | Configurazione per canale. |
| `NOTIFICATIONS__TELEGRAM__BOT_TOKEN` / `__BOT_USERNAME` / `__SUBSCRIPTIONS__ENABLED` | Il bot delle iscrizioni per comune (#838): un bot dedicato creato con @BotFather, separato da quelli degli operatori (long polling e webhook sullo stesso token vanno in conflitto). Gira in `core` (`limen worker`); `api` lo legge solo per la pagina `#/notifiche`. Dopo averle cambiate: `docker compose up -d --no-deps api core`. |
| `ALERT__MIN_LEVEL` | `Low` / `Moderate` / `High` (default) / `VeryHigh`. |
| `ALERT__DEDUP_WINDOW_MINUTES` | default 180. |
| `ALERT__MAP_BASE_URL` | Destinazione dei deep link degli alert. |

Le variabili per partire sono in `.env.example`, nella root del repository; le
altre in un modello per contesto, `env/*.env.example`.

## Target A — Neon (dev / test)

Il percorso più rapido "laptop pulito → stack funzionante". Neon
serverless Postgres include PostGIS; pg_cron non è disponibile, quindi
APScheduler esegue i job periodici. **Neon è consentito solo per
dev/test**, mai in produzione.

```bash
export DB__CONNECTION_STRING="postgresql://user:password@ep-xxxx.aws.neon.tech/limen?sslmode=require"
export SCHEDULER__CACHE_CLEANUP=apscheduler

uv sync --all-groups
uv run limen migrate
uv run limen seed
uv run limen bootstrap-static
uv run limen serve
```

Frontend (terminale separato):

```bash
cd frontend
cp .env.local.example .env.local
npm ci
npm run dev
# → http://localhost:5173
```

Note:

* **Branching**: apri un branch Neon per ogni feature; il runner delle
  migrazioni è idempotente, quindi lo stesso `limen migrate` funziona su
  ogni branch.
* **Scale-to-zero**: Neon va in ibernazione dopo un periodo di
  inattività; la prima richiesta dopo una lunga pausa richiederà qualche
  secondo in più.

## Target B — VPS self-hosted + Docker (demo + prod)

È il target di produzione canonico. Singola VPS, Docker engine,
docker compose (niente Kubernetes). Nessun cloud provider.

### Demo / host singolo

```bash
# Sulla VPS, come utente di deploy:
git clone https://github.com/agent-engineering-studio/limen.git
cd limen
docker compose -f infra/docker/docker-compose.demo.yml up -d --build

# Con il profilo geoserver (GeoServer PostGIS come sorgente dati statici ISPRA):
docker compose -f infra/docker/docker-compose.demo.yml --profile geoserver up -d --build

# Con l'observability affiancata:
docker compose \
  -f infra/docker/docker-compose.demo.yml \
  -f infra/docker/docker-compose.observability.yml \
  up -d --build
```

Lo stack è in due file che `docker-compose.demo.yml` include:
`docker-compose.backend.yml` (postgres, `core`, lab, lab-api, lab-updater, mcp,
mosquitto) e `docker-compose.frontend.yml` (api, pg_tileserv, frontend,
frontend-static, proxy). `core` (`limen-core`, ex `worker`, comando `limen
worker`) applica le migrazioni, imposta le password dei ruoli e crea il database
di MLflow prima di registrare i job; l'API e il laboratorio partono quando è
sano. Il nome del progetto e i volumi (`limen-pgdata`, `limen-objects`, …) restano
in `docker-compose.demo.yml`, con gli stessi nomi di prima.

Servizi esposti:

| Servizio | Porta | Note |
|---|---|---|
| Postgres + PostGIS | 5432 | Volume persistente `limen-pgdata`. |
| Limen API | 8080 | `/docs`, `/health`, `/api/*`. |
| pg_tileserv | 7800 | Vector tile, come ruolo `limen_tiles` (#269): password in `DB__TILES_PASSWORD`, `make up` si ferma se manca. |
| Mosquitto | 1883 | Broker MQTT locale. |
| Frontend (`--profile frontend`) | 5173 | Vite dev server. |
| Grafana | 3000 | Quando è attivo anche il compose di observability. Su loopback (`LIMEN_GRAFANA_BIND`). |
| OTLP gRPC | 4317 | Ingress del collector OpenTelemetry. Su loopback (`LIMEN_OTLP_BIND`): l'API lo raggiunge sulla rete dello stack. |
| OTLP HTTP | 4318 | Come sopra. |

Tutte sono pubblicate su `127.0.0.1` (una variabile `LIMEN_*_BIND` per servizio,
elencate in `env/network.env.example`): Docker scavalca ufw, quindi da fuori si passa
dal reverse proxy su 443. `tests/unit/test_compose_porte.py` fallisce se un
compose pubblica una porta senza indirizzo esplicito.

### Hardening di produzione

* **DBaaS**: se è disponibile un PostgreSQL gestito con PostGIS, punta
  `DB__CONNECTION_STRING` verso di esso e rimuovi il servizio `postgres`
  dal compose.
* **TLS**: metti davanti all'API nginx o Caddy con ACME per
  `api.limen.example`; redirect `:80` → `:443`.
* **Object storage**: passa a S3-compatibile (sidecar MinIO / R2 / B2).
  PostGIS continua a memorizzare solo i riferimenti.
* **Backup**: vedi [`runbook.md`](./runbook.md). `pg_basebackup` notturno
  verso un volume esterno.
* **Segreti**: conserva le chiavi provider + i secret Clerk in un file
  `.env` per-ambiente, montato in sola lettura nel container; non
  includerli mai nell'immagine.

### Deploy da CI

Non c'è un workflow di deploy verso il server self-hosted. La CI pubblica
`ghcr.io/agent-engineering-studio/limen-api`, ma il compose non la usa ancora
(costruisce `limen/api:0.1` sull'host; il passaggio alle immagini GHCR è
#303): l'aggiornamento è un `git pull` nella cartella del deploy seguito da

```bash
make up    # ricostruisce le immagini e ricrea i container
```

che usa `infra/docker/docker-compose.demo.yml` e il `.env` della stessa
cartella. Portabilità e ripristino su un altro server: [Un server
nuovo](#un-server-nuovo) ed epic #308.

### Primo aggiornamento a limen-core (#884)

Il primo deploy dopo #884 (`make deploy` porta `core api mcp lab-agents`) ha
tre passi a mano, descritti anche nel [runbook](./runbook.md#primo-aggiornamento-a-limen-core-884):

1. La password del ruolo `limen_lab_agents` (`lab-agents` si rifiuta di
   girare come proprietario dello schema), una volta sola, prima del deploy:

   ```bash
   grep -q DB__LAB_AGENTS_PASSWORD .env || echo DB__LAB_AGENTS_PASSWORD=$(openssl rand -hex 24) >> .env
   ```

2. Fermare `lab` e `lab-api` per il primo deploy: seguono main da soli e non
   devono girare mentre `limen-core` applica le migrazioni nuove.

   ```bash
   docker stop limen-lab-updater limen-lab limen-lab-api
   make deploy            # core api mcp lab-agents
   docker start limen-lab limen-lab-api limen-lab-updater   # a limen-core sano
   ```

3. Se `limen-worker` resta in `docker ps` (orfano di un `docker compose up` a
   mano): `docker rm -f limen-worker`. Con due scheduler ogni job gira due
   volte.

`lab-agents` usa il tag di core (`LIMEN_IMAGE_TAG`), non quello del
laboratorio: i suoi job scrivono testo di servizio pubblico contro lo schema di
core, e con `LIMEN_LAB_IMAGE_TAG=latest` davanti al database ripartiva ogni
cinque minuti in attesa delle migrazioni. Cambia con `make deploy`, come API e
worker; `lab-updater` ricrea solo `lab` e `lab-api` (R39).

L'API (`/ready`) è pronta solo con tutte le migrazioni del suo codice
applicate; senza `limen-core` esce dopo cinque minuti. Le query delle allerte
per comune vanno misurate con `EXPLAIN ANALYZE` su una copia di produzione,
mai sul database di produzione. Il passaggio a `ALERT__LEVEL=comune` spedisce
al primo sweep ogni comune già in allerta, e dal livello di bypass in su
scavalca il tetto orario: farlo in un'ora calma.

## LLM in produzione

Il motore predefinito è il **server di inferenza self-hosted llama.cpp**
(`llama-swap` davanti a `llama-server`, forma OpenAI su `/v1/chat/completions`).
Imposta `LLM__LLAMACPP_BASE_URL` verso quel server — dai container usa
`host.docker.internal`, non `127.0.0.1`. **Claude API resta disponibile ma
opzionale**: basta valorizzare `ANTHROPIC_API_KEY` e vince sul motore locale,
senza altre modifiche.

> **Cambio non retrocompatibile.** Il fallback senza credenziali era Ollama, ora
> è llama.cpp. Il VPS Aruba imposta solo `LLM__OLLAMA_BASE_URL` e si affidava al
> fallback implicito: **va aggiunto `LLM__PROVIDER=ollama`**, altrimenti il
> backend cerca llama.cpp su `127.0.0.1:8080` e non lo trova.

Timeout: `LLM__LLAMACPP_TIMEOUT_SECONDS` vale 600 s di default. Non è
sovradimensionato — una richiesta che arriva mentre llama-swap sta caricando un
altro modello attende lo swap, e il modello batch da 17,7 GB su disco rotante
impiega ~2 minuti solo per arrivare in VRAM.

## Garanzie provider-agnostiche

Valgono su tutti i target — sono il contratto di design:

1. Le migrazioni sono idempotenti: eseguire `limen migrate` più volte è
   un no-op quando non ci sono nuovi file in sospeso.
2. Lo scoring engine è puro: input identico ⇒ output identico, ovunque
   venga eseguito.
3. I canali di notifica sono indipendenti: un bot Telegram mal
   configurato non blocca mai MQTT o Email.
4. `mv_latest_risk` è l'unica sorgente delle tile: qualsiasi DB
   raggiungibile dall'API può ospitare la matview e pg_tileserv la legge.
5. La SPA frontend non contiene mai codice specifico dell'ambiente —
   variano solo `VITE_API_URL` e `VITE_TILESERV_URL` per deployment.
