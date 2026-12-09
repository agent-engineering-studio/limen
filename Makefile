# Limen — developer Makefile

UV ?= uv

# Base PostGIS image for the built db image. Upstream postgis/postgis lacks an
# arm64 manifest, so on Apple Silicon default to the multi-arch imresamu image.
ifeq ($(shell uname -m),arm64)
POSTGIS_BASE ?= imresamu/postgis:16-3.5
else
POSTGIS_BASE ?= postgis/postgis:16-3.5
endif
export POSTGIS_BASE
# Una sola radice per i dati del deployment (#302): dataset, report, modelli,
# mlruns, sorgenti statiche, sensori. Dal .env, o la cartella `data/` del repo
# (la stessa che i compose risolvono come `../../data`). Se la imposti, assoluta.
DATA_ROOT ?= $(or $(shell grep -s '^DATA_ROOT=' .env | cut -d= -f2-),$(shell grep -s '^LIMEN_DATA_ROOT=' .env | cut -d= -f2-),$(CURDIR)/data)
# I dati condivisi con GeoServer (DTM, CORINE, geolitologia): dove li monta
# il compose, cioè GEOSERVER_SHAPEFILE_DIR o la radice.
GEOSERVER_SHAPEFILE_DIR ?= $(or $(shell grep -s '^GEOSERVER_SHAPEFILE_DIR=' .env | cut -d= -f2-),$(DATA_ROOT)/geoserver)

COMPOSE_DEV  := infra/docker/docker-compose.dev.yml
COMPOSE_DEMO := infra/docker/docker-compose.demo.yml
COMPOSE_OBS  := infra/docker/docker-compose.observability.yml
COMPOSE_GEOSERVER := infra/docker/docker-compose.geoserver.yml
COMPOSE_METEO := infra/docker/docker-compose.meteo.yml
COMPOSE_BACKUP := infra/docker/docker-compose.backup.yml
COMPOSE_SENSORI := infra/docker/docker-compose.sensori.yml
COMPOSE_IRENE := infra/docker/docker-compose.irene.yml
# Unified stack: operational services + GeoServer, one project, one network.
# Repo-root .env feeds compose ${VAR} interpolation (e.g. SCORING__MODE);
# without --env-file compose only reads infra/docker/.env, which doesn't exist.
# Con il broker dei sensori configurato, il worker monta il certificato
# dell'ingestore v2 (#252); senza, l'overlay non c'è.
COMPOSE_SENSORI_WORKER := $(if $(shell grep -s '^LIMEN_SENSORI_DIR=.' .env),-f infra/docker/docker-compose.sensori-worker.yml)
# Meteo e IRENE sono servizi dello stesso progetto e della stessa rete: i loro
# file stanno in ogni comando sul progetto `limen`, perché un
# `up --remove-orphans` senza un file ne cancella i container (un profilo
# spento invece no). Si accendono con i profili `meteo` e `irene`.
COMPOSE_STACK := -f $(COMPOSE_DEMO) -f $(COMPOSE_GEOSERVER) -f $(COMPOSE_METEO) -f $(COMPOSE_IRENE)
COMPOSE_ALL  := $(if $(wildcard .env),--env-file .env) $(COMPOSE_STACK) $(COMPOSE_SENSORI_WORKER) -p limen
# Il solo stack GeoServer, con lo stesso progetto e lo stesso .env dello stack
# completo. Entrambi servono: `-p limen` perché i container hanno un
# `container_name` fisso e senza progetto compose ne creerebbe di nuovi con lo
# stesso nome; `--env-file .env` perché altrimenti compose legge
# `infra/docker/.env`, che non esiste, e GEOSERVER_SHAPEFILE_DIR resta al
# default — che punta a una directory vuota.
COMPOSE_GS   := $(if $(wildcard .env),--env-file .env) -f $(COMPOSE_GEOSERVER) -p limen
COMPOSE_BK   := $(if $(wildcard .env),--env-file .env) -f $(COMPOSE_BACKUP)
COMPOSE_SN   := $(if $(wildcard .env),--env-file .env) -f $(COMPOSE_SENSORI)
# IRENE, il nowcast appreso di FBK (dpc-radar#55). Parte con `make up`, alla
# fine; la prima volta scarica 770 MB di pesi e chiede 7 GB di memoria, quindi
# un host che non li ha lo spegne con LIMEN_IRENE=0 nel .env. Se non parte,
# `make up` lo dice e va avanti: lo stack non dipende da lui.
IRENE_IN_UP  := $(if $(shell grep -s '^LIMEN_IRENE=0' .env),,1)

# Il bootstrap GeoServer legge una directory di dataset montata dall'host. Chi
# l'ha clonata è di norma chi lancia `make`, quindi gli si passa il proprio
# uid: l'immagine gira come 10001 e una directory a 700 le sarebbe illeggibile.
export GEO_INIT_UID := $(shell id -u)
export GEO_INIT_GID := $(shell id -g)
# Immagini tirate da GHCR invece che costruite qui (#303): basta
# LIMEN_IMAGE_PREFIX (con LIMEN_IMAGE_TAG) nel .env. È il modo di produzione,
# quindi la SPA è quella statica e non il dev server di Vite.
REGISTRO := $(shell grep -s '^LIMEN_IMAGE_PREFIX=.' .env)
UP_BUILD := $(if $(REGISTRO),--no-build,--build)
# Con LIMEN_DOMINIO nel .env il reverse proxy è in compose (Caddy, #306): serve
# la SPA statica, perché è quella che il proxy inoltra.
DOMINIO := $(shell grep -s '^LIMEN_DOMINIO=.' .env)
# Il profilo essenziale (#426): Postgres, core, API, tile, mappa, proxy.
# GeoServer serve solo ai WMS di PAI e IFFI (i numeri leggono i vettori dal
# database di Limen) e il server MCP solo agli agenti AI: si accendono a
# richiesta, perché insieme pesano ~2 GB e su un portatile da 16 GB fanno la
# differenza fra uno stack che parte e uno che va in swap.
GEOSERVER := $(shell grep -s '^LIMEN_GEOSERVER=1' .env)
AGENTI := $(shell grep -s '^LIMEN_AGENTI=1' .env)
UP_PROFILES  := --profile meteo $(if $(GEOSERVER),--profile geoserver )--profile $(if $(or $(REGISTRO),$(DOMINIO)),frontend-static,frontend)$(if $(DOMINIO), --profile proxy)$(if $(AGENTI), --profile agenti)$(if $(and $(REGISTRO),$(shell grep -s '^LIMEN_LAB_IMAGE_TAG=.' .env)), --profile lab-follows-main)
# Il servizio lab-updater monta il repository allo stesso percorso (#866).
export LIMEN_REPO_DIR := $(CURDIR)
# Senza registro le immagini sono costruite sul posto: il laboratorio usa il
# tag del deploy, mai `limen/api:latest` da Docker Hub. Vuota vince sul .env.
ifeq ($(REGISTRO),)
export LIMEN_LAB_IMAGE_TAG :=
endif
# Dietro il proxy la SPA chiama API, tile e WMS sulla propria origine (Codex,
# #330): costruita qui con i default del compose chiederebbe localhost:8080,
# cioè il computer di chi guarda. Un valore nel .env vince sempre.
ifneq ($(DOMINIO),)
ifeq ($(shell grep -s '^VITE_API_URL=' .env),)
export VITE_API_URL := /
endif
ifeq ($(shell grep -s '^VITE_TILESERV_URL=' .env),)
export VITE_TILESERV_URL := /tiles
endif
ifeq ($(shell grep -s '^VITE_GEOSERVER_WMS_URL=' .env),)
export VITE_GEOSERVER_WMS_URL := /geoserver/ispra/wms
endif
endif

# `make build` spans EVERY compose file, not just the ones `make up` starts:
# a build target that silently skips half the stack is worse than no target.
# Deliberately separate from COMPOSE_ALL/UP_PROFILES — `make up` must NOT
# start the observability sidecar.
COMPOSE_BUILD := $(if $(wildcard .env),--env-file .env) \
                 -f $(COMPOSE_DEMO) -f $(COMPOSE_GEOSERVER) \
                 -f $(COMPOSE_OBS) -p limen
# No `kg` profile: the knowledge-graph sidecar is not a service of any compose
# here — it runs from its own repo (see the note in docker-compose.demo.yml).
BUILD_PROFILES ?= --profile geoserver --profile frontend

.PHONY: migra-cartelle fetch-static inference-up inference-up-cpu inference-down inference-logs inference-check help install docs-links docs-bundle \
        up down build rebuild pull up-host-ollama \
        up-dev down-dev logs migrate seed immagine db-up up-stack backup backup-elenco backup-up backup-down restore bootstrap-static calibrate backtest serve \
        data-status static-data flood-data flood-events backtest-flood fire-history \
        logs-core logs-worker \
        demo demo-down demo-walkthrough \
        observability observability-down \
        geoserver-up geoserver-down geoserver-init geoserver-logs geoserver-sync dtm-vrt osm-data radar-data \
        meteo-up meteo-down meteo-sync meteo-check meteo-logs \
        weather-profile weather-autonomous weather-public \
        irene-up irene-down irene-check irene-logs legacy-projects \
        sensori-ca-init sensori-up sensori-down sensori-logs sensori-check sensori-crl \
        test test-unit test-integration test-frontend \
        lint format typecheck check clean deploy

help:
	@echo "Limen — common developer targets"
	@echo ""
	@echo "Full stack (one command)"
	@echo "  make up                 start operational + GeoServer stack, seed + geoserver-sync (idempotent)"
	@echo "  make down               tear down the full stack"
	@echo "  make build              build owned + pull third-party images, ALL compose files (NOCACHE=1)"
	@echo "  make rebuild            down + build + up (full local refresh)"
	@echo "  make deploy             produzione da ../limen-deploy a origin/main (DEPLOY_REF=sha), solo con CI verde"
	@echo "  make pull               pull LIMEN_IMAGE_TAG from GHCR (LIMEN_IMAGE_PREFIX in .env, #303)"
	@echo "  make up-host-ollama     alias of 'make up' (host Ollama is the default)"
	@echo ""
	@echo "Backend setup"
	@echo "  make install            install runtime + dev deps via uv"
	@echo "  make up-dev             start local Postgres+PostGIS (compose dev)"
	@echo "  make down-dev           stop local Postgres+PostGIS"
	@echo "  make logs               tail Postgres container logs"
	@echo "  make migrate            apply pending SQL migrations"
	@echo "  make seed               apply migrations + seed Puglia/Basilicata AOIs + grids"
	@echo "  make bootstrap-static   fill cell_static_factors (IFFI density + PAI + distance)"
	@echo ""
	@echo "Dati per cella (quali layer ci sono, e come caricarli)"
	@echo "  make data-status        quali layer statici sono caricati e cosa blocca gli altri"
	@echo "  make static-data        carica tutti i layer configurati + riepilogo"
	@echo "  make flood-data         come static-data, con il focus sull'alluvione"
	@echo "  make logs-core          log di limen-core (migrazioni, scheduler + IoT)"
	@echo "  make fire-history       archivio FIRMS 2000+ : densità e truth set incendi"
	@echo "  make flood-events       truth set alluvione da Copernicus EMS (pubblico)"
	@echo "  make backtest-flood     rigioca i perimetri: hit rate, tasso di base, FAR"
	@echo "  make imperviousness-data  scarica il raster CLMS del suolo sigillato (EEA, aperto)"
	@echo "  make water-wetness-data   scarica l'HRL WaterWetness 2018 (EEA, aperto, #420)"
	@echo "  make dtm-vrt            mosaico virtuale sulle tessere DTM (serve GDAL sull'host)"
	@echo "  make calibrate          run §2.5 calibration (s_static + S↔ISPRA gate)"
	@echo "  make backtest           replay the Oct 2018 storm and write the report"
	@echo "  make serve              FastAPI on :8080"
	@echo ""
	@echo "End-to-end demo"
	@echo "  make demo               bring up the full Postgres+API+pg_tileserv+Mosquitto stack"
	@echo "                          + seed + bootstrap-static + monitor-once for Puglia"
	@echo "  make demo-walkthrough   print the curl examples + browser URLs"
	@echo "  make demo-down          tear down the demo stack"
	@echo "  make observability      bring up Grafana LGTM (alongside demo)"
	@echo "  make observability-down stop the observability stack"
	@echo ""
	@echo "GeoServer vector-data layer (opt-in, mcp-geo-server)"
	@echo "  make meteo-up           istanza Open-Meteo propria (profilo meteo, opt-in)"
	@echo "  make meteo-sync         un sync a mano (quello continuo gira in meteo-up)"
	@echo "  make meteo-check        canary: ogni consumatore riceve serie non nulle?"
	@echo "  make weather-profile    profilo meteo in uso (public|autonomous) e URL di ogni endpoint"
	@echo "  make weather-autonomous canary, poi OPENMETEO__PROFILE=autonomous e api/worker ricreati"
	@echo "  make weather-public     rollback: OPENMETEO__PROFILE=public (idempotente, senza canary)"
	@echo "  make irene-up           IRENE, nowcast appreso di FBK (parte anche con make up; LIMEN_IRENE=0 lo spegne)"
	@echo "  make irene-check        IRENE risponde? quale modello ha caricato?"
	@echo "  make sensori-ca-init    CA dei sensori + certificati di server e ingestore (#260)"
	@echo "  make sensori-up         broker MQTT dei sensori (profilo sensori, opt-in)"
	@echo "  make sensori-check      anonimo, CA estranea, ACL, revoca: tutto rifiutato?"
	@echo "  make sensori-crl        rigenera la CRL (dieci anni; la rifà anche ogni revoca)"
	@echo "  make geoserver-up       GeoServer + PostGIS + web UI + MCP agent + bootstrap"
	@echo "  make geoserver-init     (re)load shapefiles into PostGIS + publish + style"
	@echo "  make geoserver-logs     tail the GeoServer stack logs"
	@echo "  make geoserver-down     tear down the GeoServer stack (keep volumes)"
	@echo ""
	@echo "Quality"
	@echo "  make test               backend pytest"
	@echo "  make test-unit          unit tests only (no Docker)"
	@echo "  make test-integration   integration tests (Docker required)"
	@echo "  make test-frontend      Vitest + ESLint inside frontend/"
	@echo "  make lint               ruff check"
	@echo "  make format             ruff format"
	@echo "  make typecheck          mypy --strict"
	@echo "  make check              lint + typecheck + tests"
	@echo "  make clean              caches + build artefacts"

# ---------------------------------------------------------------------------
# Full stack (operational + GeoServer) — one command, idempotent data refresh
# ---------------------------------------------------------------------------
# The GeoServer PostGIS + data volumes are declared `external` (shared between
# `make up` and `make geoserver-up` without compose project-ownership warnings);
# create them idempotently before any stack that mounts them.
gs-volumes:
	@docker volume create limen-geoserver-pgdata >/dev/null
	@docker volume create limen-geoserver-gsdata >/dev/null
	@docker volume create limen-idrogeo-cache >/dev/null
	@mkdir -p "$(DATA_ROOT)/ispra-idrogeo"   # i dati di idrogeo-mcp, sotto la radice comune
	@docker volume create limen-copernicus-ems-cache >/dev/null
	@mkdir -p "$(DATA_ROOT)/copernicus-ems"   # i dati di copernicus-ems-mcp, sotto la radice comune

# Fino al 9/12/2026 meteo e IRENE erano progetti compose a parte (`limen-meteo`,
# `limen-irene`): i loro container, con lo stesso container_name, impedirebbero
# a quelli del progetto `limen` di nascere. Si tolgono solo i container; i
# volumi hanno nomi fissi e restano.
legacy-projects:
	@for p in limen-meteo limen-irene; do \
	  ids=$$(docker ps -aq --filter label=com.docker.compose.project=$$p); \
	  [ -z "$$ids" ] || { echo "[up] tolgo i container del vecchio progetto $$p"; docker rm -f $$ids >/dev/null; }; \
	done

up: up-stack
	@echo ""
	@echo "[up] sorgenti + fattori statici, sull'HOST (che legge i raster e .env)."
	@echo "     geoserver-sync sta qui e non nel container: lo script e' l'unica"
	@echo "     descrizione della sequenza, e farlo due volte costava due volte."
	@echo "     Idempotente sul COSTO (#101): salta i passi la cui sorgente non è"
	@echo "     cambiata. La PRIMA esecuzione però paga tutto — misurato sul DTM 5 m,"
	@echo "     ~2m45s ogni 11k celle, cioè ~1.5-2h sulle 312k delle 20 regioni."
	@echo "     Forzare il ricalcolo:  LIMEN_BOOTSTRAP_FORCE=1 make bootstrap-static"
	@LIMEN_COMPOSE="$(COMPOSE_ALL)" bash scripts/load_static_data.sh

# Lo stack senza i dati statici: avvio, attesa dell'API, seed. È la parte
# obbligatoria per nuovo_host.sh (#306), che i dati statici li tratta a parte.
up-stack: gs-volumes legacy-projects
	@grep -qs '^DB__TILES_PASSWORD=[0-9a-f]\{32,\}$$' .env || { \
	  echo "[up] manca DB__TILES_PASSWORD nel .env: senza, pg_tileserv non entra e la mappa resta senza tile (#269)."; \
	  echo "     echo DB__TILES_PASSWORD=\$$(openssl rand -hex 24) >> .env"; exit 1; }
	$(if $(REGISTRO),@$(MAKE) --no-print-directory pull)
	# --remove-orphans: il vecchio `limen-worker` non è più un servizio, e due
	# scheduler farebbero girare ogni job due volte.
	# Il profilo `meteo` è in UP_PROFILES: senza l'istanza meteo propria ogni
	# sweep degrada, pioggia «non misurata» per le frane e nessuna catena FWI
	# per gli incendi (2026-12-04).
	docker compose $(COMPOSE_ALL) $(UP_PROFILES) up -d --remove-orphans $(UP_BUILD)
	@echo "[up] waiting for the API to become ready…"
	@for i in $$(seq 1 40); do \
	  docker compose $(COMPOSE_ALL) exec -T api python -c \
	    "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8080/ready', timeout=2).status==200 else 1)" \
	    >/dev/null 2>&1 && break; \
	  sleep 3; \
	done
	@echo "[up] seed (AOIs + griglia) nel container"
	docker compose $(COMPOSE_ALL) exec -T api limen seed
	$(if $(IRENE_IN_UP),@$(MAKE) --no-print-directory irene-up || echo "[up] IRENE non è partito: lo stack va avanti senza (make irene-logs; LIMEN_IRENE=0 nel .env per non avviarlo)")
	@echo ""
	@echo "[up] Stack ready:"
	@echo "   API      http://localhost:8080/docs      Frontend  http://localhost:5173"
	@echo "   GeoServer http://localhost:8081/geoserver Web UI    http://localhost:8000"

# La produzione gira da un worktree staccato (`limen-deploy`) con lo stesso
# progetto, lo stesso .env e gli stessi volumi di `make up` — gli stessi file
# compose di COMPOSE_ALL, overlay dei sensori compreso — ma con il codice di
# DEPLOY_REF e non del checkout di sviluppo, che resta libero. Ricostruisce
# sempre (--build) solo DEPLOY_SERVICES, più la SPA statica se frontend/ è
# cambiato; le migrazioni le applica limen-core all'avvio. Si rifiuta se i test del
# commit (backend, integration, frontend) non sono verdi; non aspetta il push
# delle immagini su GHCR, che qui non servono perché si costruiscono sul posto.
# Il confronto parte dall'ultimo deploy riuscito (refs/deploy/ultimo), non dal
# HEAD del worktree: una build fallita lo ha già spostato, e il secondo giro
# perderebbe la SPA (Codex, #368). E anche dal HEAD del worktree: un deploy
# fallito può aver già ricostruito la SPA, e tornare all'ultimo riuscito deve
# rifarla (Codex, #369).
#   make deploy                         origin/main
#   make deploy DEPLOY_REF=3eadcda      un commit preciso (anche per tornare indietro)
DEPLOY_DIR ?= $(abspath $(CURDIR)/../limen-deploy)
DEPLOY_REF ?= origin/main
DEPLOY_SERVICES ?= core api mcp lab-agents
# Il fetch passa da HTTPS: su questo host SSH verso GitHub non è autorizzato.
# `|` e non `#` come separatore del sed: GNU make prima della 4.3 (quella di
# macOS è la 3.81) legge `#` dentro $(shell …) come un commento, e il Makefile
# intero non si caricava più.
ORIGIN_HTTPS := $(shell git remote get-url origin 2>/dev/null | sed -E 's|^git@github.com:|https://github.com/|')
COMPOSE_DEPLOY := --env-file $(CURDIR)/.env $(COMPOSE_STACK) \
  $(if $(COMPOSE_SENSORI_WORKER),-f infra/docker/docker-compose.sensori-worker.yml) \
  $(if $(wildcard $(DEPLOY_DIR)/infra/docker/mlruns-override.yml),-f infra/docker/mlruns-override.yml) -p limen

deploy:
	@test -e "$(DEPLOY_DIR)/.git" || { echo "[deploy] $(DEPLOY_DIR) non è un checkout: git worktree add --detach $(DEPLOY_DIR) main"; exit 1; }
	@git -C "$(DEPLOY_DIR)" diff --quiet HEAD || { echo "[deploy] $(DEPLOY_DIR) ha modifiche non committate: non lo tocco"; exit 1; }
	git fetch -q $(ORIGIN_HTTPS) main:refs/remotes/origin/main
	@set -e; \
	da=$$(git rev-parse --short refs/deploy/ultimo 2>/dev/null || git -C "$(DEPLOY_DIR)" rev-parse --short HEAD); \
	a=$$(git rev-parse --short "$(DEPLOY_REF)^{commit}"); \
	if command -v gh >/dev/null 2>&1; then \
	  corsa=$$(gh run list --commit "$$(git rev-parse $$a)" --workflow ci --json databaseId -q '.[0].databaseId' 2>/dev/null); \
	  verdi=$$([ -n "$$corsa" ] && gh run view "$$corsa" --json jobs \
	    -q '[.jobs[] | select(.name | test("^(backend|integration|frontend) ")) | select(.conclusion == "success")] | length' 2>/dev/null || true); \
	  [ "$$verdi" = 3 ] || { echo "[deploy] i test di $$a non sono verdi ($${verdi:-0}/3 fra backend, integration, frontend): niente deploy"; exit 1; }; \
	else echo "[deploy] gh non c'è: la CI di $$a non è stata controllata"; fi; \
	echo "[deploy] $$da → $$a"; \
	git --no-pager log --oneline "$$da..$$a" | head -20; \
	mig=$$(git diff --name-only "$$da" "$$a" -- src/limen/data/migrations | wc -l); \
	[ "$$mig" -eq 0 ] || echo "[deploy] $$mig migrazioni nuove: le applica limen-core all'avvio"; \
	servizi="$(DEPLOY_SERVICES)"; profili=""; \
	costruito=$$(git -C "$(DEPLOY_DIR)" rev-parse HEAD); \
	if ! git diff --quiet "$$da" "$$a" -- frontend || ! git diff --quiet "$$costruito" "$$a" -- frontend; then \
	  servizi="$$servizi frontend-static"; profili="--profile frontend-static"; fi; \
	git -C "$(DEPLOY_DIR)" checkout -q --detach "$$a"; \
	cd "$(DEPLOY_DIR)" && docker compose $(COMPOSE_DEPLOY) $$profili up -d --build --no-deps --remove-orphans $$servizi; \
	pronta=0; \
	for i in $$(seq 1 40); do \
	  docker compose $(COMPOSE_DEPLOY) exec -T api python -c \
	    "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8080/ready', timeout=2).status==200 else 1)" \
	    >/dev/null 2>&1 && { pronta=1; break; }; \
	  sleep 3; \
	done; \
	docker compose $(COMPOSE_DEPLOY) $$profili ps $$servizi --format '{{.Service}}\t{{.Status}}'; \
	[ "$$pronta" -eq 1 ] || { echo "[deploy] l'API non è pronta dopo due minuti: deploy NON riuscito"; exit 1; }; \
	git update-ref refs/deploy/ultimo "$$(git rev-parse $$a)"; \
	echo "[deploy] $$a in produzione"

down:
	docker compose $(COMPOSE_ALL) $(UP_PROFILES) --profile irene down

# Bring EVERY image in the stack up to date (native arch, local testing).
# Two steps, because the stack has two kinds of image:
#   1. build — the ones Limen owns (api, mcp, postgres)
#   2. pull  — third-party (GeoServer, pg_tileserv, mosquitto, node, otel-lgtm)
#      and cross-repo (mcp-geo-server, pulled pre-built from GHCR: there is no
#      build context for it inside Limen, by design)
# `--ignore-buildable` keeps step 2 from trying to pull what step 1 just built.
# NOCACHE=1 forces a from-scratch build; default reuses the layer cache.
build: gs-volumes
	docker compose $(COMPOSE_BUILD) $(BUILD_PROFILES) build $(if $(NOCACHE),--no-cache)
	docker compose $(COMPOSE_BUILD) $(BUILD_PROFILES) pull --ignore-buildable
	@echo "[build] built + pulled every image across demo/geoserver/observability"
	@echo "[build] NOT covered: knowledge-graph sidecar (image unpublished — see BUILD_PROFILES)"

# Full refresh of the local test environment: down → build → up.
rebuild: down build up

# `make up` already talks to the HOST Ollama (host.docker.internal);
# explicit alias for clarity.
up-host-ollama: up

# ---------------------------------------------------------------------------
# Docker images — build every Limen-owned image (GeoServer/pg_tileserv/etc.
# are pulled, not built). Tags match the compose files. Built for
# linux/amd64 (the self-hosted VPS deploy target) so it works from an
# Apple-Silicon dev box too — the postgis/postgis base has no arm64 manifest.
# ---------------------------------------------------------------------------
PLATFORM ?= linux/amd64

build-images:
	docker build --platform $(PLATFORM) -f infra/postgres/Dockerfile.db -t limen/postgres:16-3.5 infra/postgres
	docker build --platform $(PLATFORM) -f infra/docker/Dockerfile.api  -t limen/api:0.1 .
	( cd frontend && npm ci && npm run build )
	@echo "[build-images] built limen/postgres:16-3.5, limen/api:0.1 (also mcp) ($(PLATFORM)) + frontend dist/"

# ---------------------------------------------------------------------------
# Backend
# ---------------------------------------------------------------------------
install:
	$(UV) sync --all-groups

up-dev:
	docker compose -f $(COMPOSE_DEV) up -d --build

down-dev:
	docker compose -f $(COMPOSE_DEV) down

logs:
	docker compose -f $(COMPOSE_DEV) logs -f postgres

# I job vivono nel container `core` (#77): `logs api` non mostra più uno
# `scheduler.registered`, ed è il modo più veloce di accorgersi che la
# separazione è in piedi. `logs-worker` è il vecchio nome.
logs-core logs-worker:
	docker compose -p limen logs -f core

migrate:
	$(UV) run limen migrate

seed:
	$(UV) run limen seed

bootstrap-static:
	$(UV) run limen bootstrap-static

# Quali fattori per cella sono popolati, e quale variabile blocca i mancanti.
# Sola lettura: sicuro anche in produzione.
data-status:
	$(UV) run limen data-status

# Carica ogni layer la cui sorgente è configurata, e dice a voce alta quali
# non lo sono e perché. Non scarica i dataset che richiedono registrazione
# (TINITALY, CORINE, CLMS): li nomina, con dove prenderli.
static-data:
	@LIMEN_COMPOSE="$(COMPOSE_ALL)" bash scripts/load_static_data.sh

# Stesso percorso, con la nota sul layer che per l'alluvione è decisivo: senza
# il mosaico idraulico ISPRA la mappa alluvione resta uniforme.
flood-data:
	@LIMEN_COMPOSE="$(COMPOSE_ALL)" bash scripts/load_static_data.sh flood

# Suolo sigillato per l'amplificazione del ramo pluviale. Il prodotto è quello
# di Copernicus Land, che chiede un account; l'EEA serve lo stesso layer su un
# ImageServer aperto, quindi qui non serve nessuna credenziale.
# Idempotente: con il file già presente non scarica niente.
# Le sorgenti statiche che si scaricano senza account (#305), sotto
# DATA_ROOT, con static-manifest.json: un file che non è più quello
# scaricato ferma il comando. Con uv sull'host gira lì, altrimenti nel worker
# con la radice montata allo stesso percorso (come make static-data).
fetch-static:
	@if [ "$${LIMEN_STATICI:-}" != docker ] && command -v $(UV) >/dev/null 2>&1; then \
	  $(UV) run limen fetch-static; \
	else \
	  r=$$(realpath -m "$(DATA_ROOT)"); mkdir -p "$$r"; \
	  u=$${LIMEN_OSM_PBF_URL:-$$(grep -s '^LIMEN_OSM_PBF_URL=' .env | cut -d= -f2-)}; \
	  env -i PATH="$$PATH" HOME="$$HOME" docker compose $(COMPOSE_ALL) run --rm --no-deps -T \
	    --user "$$(id -u):$$(id -g)" -v "$$r:$$r" -e DATA_ROOT="$$r" \
	    $${u:+-e LIMEN_OSM_PBF_URL="$$u"} core limen fetch-static; \
	fi

imperviousness-data:
	$(UV) run limen imperviousness-fetch
	@echo
	@echo "  Ora punta la variabile al file e riempi le celle:"
	@echo "    LIMEN_IMPERVIOUSNESS_RASTER=$(DATA_ROOT)/sealing/clms_imd_2018/imd_2018_100m.tif"
	@echo "    make bootstrap-static"

water-wetness-data:
	$(UV) run limen water-wetness-fetch
	@echo
	@echo "  Ora punta la variabile al file e riempi le celle:"
	@echo "    LIMEN_WATER_WETNESS_RASTER=$(DATA_ROOT)/water_wetness/hrl_ww_2018/ww_2018_50m.tif"
	@echo "    make bootstrap-static"

# Storia del fuoco: archivio FIRMS per paese, 2000-2024. Nessuna credenziale
# (il portale di download chiede Earthdata e spedisce via email, gli archivi
# per paese sono CSV in chiaro). ~35 MB per l'Italia intera, in cache.
# Popola fire_hotspots, fire_events e fire_density, e scrive il confronto
# EFFIS/FIRMS in reports/.
fire-history:
	$(UV) run limen ingest-fire-history

# Truth set alluvione: perimetri allagati osservati di Copernicus EMS.
# Servizio pubblico, nessuna credenziale (FloodCat richiede un'utenza DPC e
# Polaris pubblica PDF). Idempotente: i vettori estratti restano in cache,
# quindi il secondo giro non riscarica i ~100 MB per attivazione.
flood-events:
	$(UV) run limen ingest-events --hazard flood

# Rigioca i perimetri: hit rate accanto al tasso di base, FAR sui soli
# giorni-cella che un passaggio satellitare ha davvero osservato.
backtest-flood:
	$(UV) run limen backtest-flood

calibrate:
	$(UV) run limen calibrate

backtest:
	$(UV) run limen backtest

ingest-events:
	$(UV) run limen ingest-events

# ML training artefacts: the enriched dataset costs ~13h of CERRA replay and
# the trained model lives in MLflow — dump both to portable files so a new
# machine restores instead of recomputing. Files land in data/backups/
# (gitignored): carry them over manually (USB, MinIO, private asset).
dump-training:
	mkdir -p data/backups
	docker exec limen-postgres pg_dump -U limen -d limen -t training_samples --data-only -Fc > data/backups/training_samples_$$(date +%F).dump
	tar czf data/backups/mlflow_$$(date +%F).tgz mlflow.db mlruns
	@ls -lah data/backups/

immagine:                    # l'immagine di core, api e mcp (costruita, o tirata da GHCR), senza avviare niente
	$(if $(REGISTRO),@$(MAKE) --no-print-directory pull,docker compose $(COMPOSE_ALL) build api)

# Senza LIMEN_IMAGE_PREFIX tira solo le immagini di terzi: `limen/api` senza
# registro sarebbe Docker Hub, cioè l'immagine di qualcun altro.
pull:                        # tira le immagini di LIMEN_IMAGE_TAG da GHCR (#303), senza avviare niente
	$(if $(REGISTRO),@grep -qs '^LIMEN_IMAGE_TAG=.' .env || { echo "[pull] con LIMEN_IMAGE_PREFIX serve LIMEN_IMAGE_TAG (es. sha-7a8dd95 o 0.7.0)"; exit 1; })
	docker compose $(COMPOSE_ALL) $(UP_PROFILES) pull $(if $(REGISTRO),,--ignore-buildable)

db-up:                       # solo Postgres, e aspetta che sia sano (ripristino da zero, #306)
	$(if $(REGISTRO),docker compose $(COMPOSE_ALL) pull postgres)
	docker compose $(COMPOSE_ALL) up -d $(if $(REGISTRO),--no-build) postgres
	@for i in $$(seq 1 60); do \
	  [ "$$(docker inspect -f '{{.State.Health.Status}}' limen-postgres 2>/dev/null)" = healthy ] && exit 0; \
	  sleep 3; \
	done; echo "[db-up] Postgres non è diventato sano in 3 minuti"; exit 1

backup:                      # backup dello stato sullo store BACKUP__* (#304), da limen-core
	docker exec limen-core limen backup

backup-elenco:
	docker exec limen-core limen backup list

backup-up:                   # MinIO locale per il backup (opt-in, infra/docker/docker-compose.backup.yml)
	docker compose $(COMPOSE_BK) --profile backup up -d --wait minio
	docker compose $(COMPOSE_BK) --profile backup run --rm minio-init

backup-down:
	docker compose $(COMPOSE_BK) --profile backup down

restore:                     # usage: make restore CONFERMA=1 [CHIAVE=backup/<istante>/] — ferma API e core, sovrascrive il DB
	@test "$(CONFERMA)" = "1" || { echo "sovrascrive il database: make restore CONFERMA=1, con API e core fermi"; exit 1; }
	docker compose $(COMPOSE_ALL) stop api core mcp pg_tileserv
	docker compose $(COMPOSE_ALL) run --rm --no-deps core limen restore --confirm $(if $(CHIAVE),--key $(CHIAVE))
	@echo "[restore] fatto: riavvia con make up"

restore-training:            # usage: make restore-training DUMP=data/backups/training_samples_YYYY-MM-DD.dump [MLTGZ=data/backups/mlflow_YYYY-MM-DD.tgz]
	@test -n "$(DUMP)" || { echo "usa: make restore-training DUMP=data/backups/training_samples_YYYY-MM-DD.dump"; ls data/backups/ 2>/dev/null; exit 1; }
	docker exec limen-postgres psql -U limen -d limen -c "TRUNCATE training_samples;"
	docker exec -i limen-postgres pg_restore -U limen -d limen --data-only < $(DUMP)
	@test -z "$(MLTGZ)" || tar xzf $(MLTGZ)
	@echo "[restore-training] done"


# Full reproducible data init for a fresh machine (all 20 regions + ITALICA
# truth set auto-downloaded from Zenodo). Idempotent: safe to re-run.
# Stessa sequenza di `make up` per i fattori statici: `load_static_data.sh` è
# l'unico posto che la descrive, così le tre strade (up / init / static-data)
# non divergono (#101).
# Copernicus EMS giù non ferma l'init: il passo notturno ems_alluvioni riprova.
init:
	$(UV) run limen migrate
	$(UV) run limen seed
	$(UV) run limen ingest-events
	-$(UV) run limen ingest-events --hazard flood
	@LIMEN_COMPOSE="$(COMPOSE_ALL)" bash scripts/load_static_data.sh
	$(UV) run limen calibrate

serve:
	$(UV) run limen serve

# ---------------------------------------------------------------------------
# Demo / end-to-end
# ---------------------------------------------------------------------------
demo:
	docker compose -f $(COMPOSE_DEMO) up -d --build --remove-orphans
	@echo "[demo] waiting for the API to become ready…"
	@for i in $$(seq 1 40); do \
	  status=$$(docker compose -f $(COMPOSE_DEMO) exec -T api python -c \
	    "import urllib.request,sys; \
	     sys.exit(0 if urllib.request.urlopen('http://localhost:8080/ready', timeout=2).status==200 else 1)" \
	    >/dev/null 2>&1 && echo ok || echo no); \
	  [ "$$status" = "ok" ] && break; \
	  sleep 3; \
	done
	@echo "[demo] seeding + bootstrap + first monitoring cycle for Puglia"
	docker compose -f $(COMPOSE_DEMO) exec -T api limen seed
	docker compose -f $(COMPOSE_DEMO) exec -T api limen bootstrap-static
	docker compose -f $(COMPOSE_DEMO) exec -T -e LIMEN_MONITOR_AOI=it-puglia \
	    -e LIMEN_MONITOR_CELL_LIMIT=25 api limen monitor-once
	@$(MAKE) demo-walkthrough

demo-down:
	docker compose -f $(COMPOSE_DEMO) down

demo-walkthrough:
	@bash scripts/demo_walkthrough.sh

observability:
	docker compose -f $(COMPOSE_DEMO) -f $(COMPOSE_OBS) up -d --build

observability-down:
	docker compose -f $(COMPOSE_DEMO) -f $(COMPOSE_OBS) down

# ---------------------------------------------------------------------------
# Inference stack in containers (LiteLLM, llama-swap, embedding)
# ---------------------------------------------------------------------------
# Sull'host attuale gira come unità systemd: questo serve a replicarlo.
# Con il .env, come gli altri compose: senza, LIMEN_MODELS_DIR e le porte
# del .env non arrivavano e i modelli si cercavano nel percorso di default.
COMPOSE_INF = docker compose $(if $(wildcard .env),--env-file .env) -f infra/docker/docker-compose.inference.yml

inference-up:  ## Avvia LiteLLM, llama-swap ed embedding
	@test -f infra/inference/secrets.env || { echo "Manca infra/inference/secrets.env: copia secrets.env.example e valorizza"; exit 1; }
	$(COMPOSE_INF) --profile gpu up -d

inference-up-cpu:  ## Senza GPU: gateway con fast/chat/extract su Claude, embedding su CPU (#306)
	@test -f infra/inference/secrets.env || { echo "Manca infra/inference/secrets.env: copia secrets.env.example e valorizza"; exit 1; }
	LIMEN_LITELLM_CONFIG=../inference/litellm.cpu.yaml $(COMPOSE_INF) up -d

inference-down:  ## Ferma lo stack d'inferenza in container
	$(COMPOSE_INF) --profile gpu down

inference-logs:  ## Log dello stack d'inferenza
	$(COMPOSE_INF) --profile gpu logs -f --tail=100

inference-check:  ## Quali modelli risponde il gateway in container
	@curl -sf http://127.0.0.1:$${LIMEN_LITELLM_PORT:-8091}/v1/models | python3 -c 'import json,sys; print([m["id"] for m in json.load(sys.stdin)["data"]])'

# ---------------------------------------------------------------------------
# GeoServer vector-data layer (opt-in — mcp-geo-server integration)
# ---------------------------------------------------------------------------
# Solo i servizi meteo: `up`/`down` senza nomi toccherebbero tutto il progetto.
METEO_SERVICES := openmeteo openmeteo-sync-ifs openmeteo-sync-icon

meteo-up: legacy-projects
	docker compose $(COMPOSE_ALL) --profile meteo up -d --no-deps $(METEO_SERVICES)

meteo-down:
	docker compose $(COMPOSE_ALL) --profile meteo rm -sf $(METEO_SERVICES)

meteo-logs:
	docker compose $(COMPOSE_ALL) --profile meteo logs -f openmeteo

# Primo avvio e cron giornaliero sono lo stesso comando: `sync` scarica solo
# cio' che manca.
meteo-sync:
	./scripts/openmeteo_sync.sh

# Il canary (#862): ogni consumatore — sweep, scheda della cella, API_30,
# archivio era5 e cerra, GloFAS, onde — con le sue variabili e i suoi modelli,
# contando i valori non nulli. Esce con 1 se una serie è vuota. L'healthcheck
# del container no: risponde anche a volume vuoto.
meteo-check:
	./scripts/openmeteo_sync.sh --check

# Il profilo meteo (#862, docs/runbook.md «Profilo meteo»). Un interruttore
# solo, OPENMETEO__PROFILE nel .env, che vince sugli OPENMETEO__*_URL singoli.
# `weather-autonomous` sonda l'istanza e scrive il profilo SOLO se il canary
# passa; `weather-public` è il rollback e non sonda niente. Entrambi ricreano
# api e worker, che leggono il .env solo alla creazione. Tutto in
# scripts/weather_profile.sh, l'unico che scrive OPENMETEO__PROFILE.
#
# `weather-profile` chiede al worker il profilo che sta usando davvero (il suo
# ambiente, non il .env); a stack fermo, quello del .env.
weather-profile:
	@docker exec limen-core limen weather-profile status 2>/dev/null || $(UV) run limen weather-profile status

weather-autonomous:
	@LIMEN_COMPOSE="$(COMPOSE_ALL)" ./scripts/weather_profile.sh autonomous

weather-public:
	@LIMEN_COMPOSE="$(COMPOSE_ALL)" ./scripts/weather_profile.sh public

# IRENE (dpc-radar#55). La prima volta scarica i pesi da Hugging Face e li
# verifica (sha256); ogni avvio li riverifica.
# L'immagine si costruisce qui (la CI non la pubblica); `up irene` porta con sé
# solo `irene-pesi`, la sua dipendenza.
irene-up: legacy-projects
	docker compose $(COMPOSE_ALL) --profile irene up -d --build irene

irene-down:
	docker compose $(COMPOSE_ALL) --profile irene rm -sf irene irene-pesi

irene-logs:
	docker compose $(COMPOSE_ALL) --profile irene logs -f irene

irene-check:
	@curl -sf http://127.0.0.1:8086/health && echo && curl -sf http://127.0.0.1:8086/model/info && echo

# Broker MQTT dei sensori (#260). La CA e le chiavi stanno in
# $LIMEN_SENSORI_DIR, fuori dal repo; il compose lo legge dal .env.
sensori-ca-init:
	./scripts/sensori_ca.sh init

sensori-up:
	docker compose $(COMPOSE_SN) --profile sensori up -d

sensori-down:
	docker compose $(COMPOSE_SN) --profile sensori down

sensori-logs:
	docker compose $(COMPOSE_SN) --profile sensori logs -f mosquitto-sensori

sensori-check:
	./scripts/sensori_broker_check.sh

# Una CRL scaduta fa rifiutare TUTTI i dispositivi: rigenerala ogni mese.
sensori-crl:
	./scripts/sensori_ca.sh crl

geoserver-up: gs-volumes
	docker compose $(COMPOSE_GS) --profile geoserver up -d

geoserver-init:
	docker compose $(COMPOSE_GS) --profile geoserver run --rm geoserver-init

geoserver-logs:
	docker compose $(COMPOSE_GS) --profile geoserver logs -f

geoserver-down:
	docker compose $(COMPOSE_GS) --profile geoserver down

# DTM tiles live in the /data folder shared with the GeoServer container.
GEOSERVER_DTM_DIR ?= $(GEOSERVER_SHAPEFILE_DIR)/dtm

geoserver-sync:                # load IFFI + PAI from GeoServer PostGIS into the operational DB
	$(UV) run limen geoserver-sync

dtm-vrt:                       # build a virtual mosaic over the 5 m DTM tiles (needs host GDAL)
	gdalbuildvrt $(GEOSERVER_DTM_DIR)/dtm5m.vrt $(GEOSERVER_DTM_DIR)/*.tif
	@echo "Built $(GEOSERVER_DTM_DIR)/dtm5m.vrt — set LIMEN_DEM_RASTER to this path."

# OSM road/rail network for the alert-exposure factor (© OpenStreetMap, ODbL).
# Country-agnostic: override OSM_PBF_URL with another Geofabrik extract.
OSM_DIR     ?= $(DATA_ROOT)/osm
OSM_PBF_URL ?= https://download.geofabrik.de/europe/italy-latest.osm.pbf
OSM_PBF      = $(OSM_DIR)/$(notdir $(OSM_PBF_URL))

radar-data:                    # IT-DPC-SRI 2010-2025 (~51 GB) con l'init di dpc-radar, riprendibile; solo per il backtest
	$(UV) run dpc-radar init $(DATA_ROOT)/dpc-radar --history

migra-cartelle:                # le cartelle dati di prima del 2026-11-25 in $(DATA_ROOT)/<libreria>; rieseguibile
	RADICE="$(DATA_ROOT)" ./scripts/migra_cartelle.sh

osm-data:                      # download the Geofabrik PBF + extract road/rail GPKGs (needs host GDAL)
	mkdir -p $(OSM_DIR)
	[ -s $(OSM_PBF) ] || { curl -fSL -C - -o $(OSM_PBF).part $(OSM_PBF_URL) && mv $(OSM_PBF).part $(OSM_PBF); }
	[ -s $(OSM_DIR)/osm_roads.gpkg ] || ogr2ogr -f GPKG $(OSM_DIR)/osm_roads.gpkg $(OSM_PBF) lines \
	  -where "highway IN ('motorway','trunk','primary','secondary')"
	[ -s $(OSM_DIR)/osm_rails.gpkg ] || ogr2ogr -f GPKG $(OSM_DIR)/osm_rails.gpkg $(OSM_PBF) lines \
	  -where "railway = 'rail'"
	@echo "Set LIMEN_OSM_ROADS=$(OSM_DIR)/osm_roads.gpkg and LIMEN_OSM_RAILWAYS=$(OSM_DIR)/osm_rails.gpkg,"
	@echo "then run \`limen bootstrap-static\` to load the network and compute per-cell distances."

# ---------------------------------------------------------------------------
# Quality
# ---------------------------------------------------------------------------
test:
	$(UV) run pytest --cov=limen

# I test lenti (seme nazionale), esclusi dal gate: girano qui e in CI su main.
test-slow:
	$(UV) run pytest -m slow

test-unit:
	$(UV) run pytest tests/unit

test-integration:
	$(UV) run pytest tests/integration -m "integration and not slow"

test-frontend:
	cd frontend && npm run lint && npm test && npm run build

lint:
	$(UV) run ruff check src tests

format:
	$(UV) run ruff format src tests

typecheck:
	$(UV) run mypy

check: lint typecheck test docs-links

# Un link rotto in una pagina divulgativa non fa fallire nessun test: lo
# scopre chi ci clicca sopra. Qui diventa un errore.
docs-links:
	$(UV) run python scripts/check_doc_links.py

# Porta le pagine di docs/guida/ dentro il bundle della SPA: la build Docker
# del frontend non ha docs/ nel contesto. Un test verifica l'allineamento.
docs-bundle:
	$(UV) run python scripts/build_docs_bundle.py

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov dist build
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
