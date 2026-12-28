# Limen — pochi comandi. Lo stack sta in scripts/stack.sh, il deploy in
# scripts/deploy.sh: qui si chiamano soltanto. Tutto il resto (dati statici,
# meteo, sensori, backup, inferenza) è in docs/manuale.md, «Operazioni».

UV ?= uv

.PHONY: help build deploy up down check test lint format typecheck

help:
	@echo "Limen"
	@echo ""
	@echo "Stack"
	@echo "  make build    immagini: da GHCR con LIMEN_IMAGE_PREFIX nel .env, altrimenti costruite qui (NOCACHE=1)"
	@echo "  make up       avvia tutto lo stack e prepara il database (idempotente)"
	@echo "  make down     ferma tutto lo stack (i volumi restano)"
	@echo "  make deploy   produzione su origin/main con le immagini GHCR, solo con CI verde"
	@echo "               (DEPLOY_REF=sha per un commit preciso, DEPLOY_DIR=… se non è ../limen-stack)"
	@echo ""
	@echo "Sviluppo"
	@echo "  make check    il gate completo (scripts/gate.sh full); veloce: scripts/gate.sh"
	@echo "  make test     pytest con la copertura (i test lenti: uv run pytest -m slow)"
	@echo "  make lint     ruff check + ruff format --check"
	@echo "  make format   ruff format"
	@echo "  make typecheck  mypy --strict"

build:
	@scripts/stack.sh build

up:
	@scripts/stack.sh up

down:
	@scripts/stack.sh down

deploy:
	@scripts/deploy.sh

check:
	@scripts/gate.sh full

test:
	$(UV) run pytest --cov=limen

lint:
	$(UV) run ruff check src tests
	$(UV) run ruff format --check src tests

format:
	$(UV) run ruff format src tests

typecheck:
	$(UV) run mypy
