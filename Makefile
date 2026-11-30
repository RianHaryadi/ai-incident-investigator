SHELL := /bin/bash
# --env-file .env makes Compose interpolate ${...} from the repository
# root .env. Without it Compose reads the project directory (infra/), so
# API_PORT and friends silently fall back to their defaults.
COMPOSE := docker compose --env-file .env -f infra/docker-compose.yml
WEB := apps/web

.DEFAULT_GOAL := help

.PHONY: help env config build up down migrate logs ps test test-api test-api-file test-eval eval test-web build-web install-web shell-api clean-web scenario scenario-cleanup

help:
	@echo "AI Incident Investigator — common commands"
	@echo ""
	@echo "  make env            Copy .env.example to .env (no overwrite)"
	@echo "  make config         Validate docker compose configuration"
	@echo "  make build          Build the api image"
	@echo "  make up             Start db + api (build if needed)"
	@echo "  make migrate        alembic upgrade head (db must be running)"
	@echo "  make down           Stop the stack (keeps the database volume)"
	@echo "  make logs           Follow api logs"
	@echo "  make ps             Show compose services"
	@echo "  make test           Run backend + frontend tests"
	@echo "  make test-api       Run backend pytest in the api container"
	@echo "  make test-api-file  FILE=tests/test_health.py"
	@echo "  make test-eval      Run eval dataset/scoring contract tests"
	@echo "  make eval  Run the held-out eval harness (writes eval/results)"
	@echo "  make test-web       Run Vitest once on the host"
	@echo "  make build-web      Type-check and build the React app"
	@echo "  make shell-api      Open a shell in the api container"
	@echo "  make scenario       Ingest db_pool_exhaustion telemetry (BASE_TIME=... optional)"
	@echo "  make scenario-cleanup BASE_TIME=2026-10-22T23:00:00Z"

env:
	@test -f .env || cp .env.example .env
	@echo ".env ready"

config: env
	$(COMPOSE) config -q
	@echo "compose config OK"

build: env
	$(COMPOSE) build api

up: env
	$(COMPOSE) up --build

migrate: env
	$(COMPOSE) up -d db
	$(COMPOSE) run --rm api alembic upgrade head

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f api

ps:
	$(COMPOSE) ps

test: test-api test-web

test-api: env
	$(COMPOSE) run --rm api python -m pytest -q

scheduler: env
	$(COMPOSE) --profile scheduler up --build scheduler

test-api-file: env
	@test -n "$(FILE)" || (echo "Usage: FILE=tests/test_health.py make test-api-file" && exit 1)
	$(COMPOSE) run --rm api python -m pytest $(FILE) -q

test-eval: env
	$(COMPOSE) run --rm api python -m pytest eval/tests -q

eval: env
	mkdir -p eval/results
	$(COMPOSE) run --rm --user "$$(id -u):$$(id -g)" \
		-v "$$(pwd)/eval/results:/app/eval/results" \
		api python -m eval.run_eval

test-web:
	cd $(WEB) && npm test -- --run

build-web:
	cd $(WEB) && npm run build

install-web:
	cd $(WEB) && npm ci

shell-api: env
	$(COMPOSE) run --rm --no-deps api bash

scenario: env
	$(COMPOSE) run --rm --no-deps api python -m scripts.run_scenario db_pool_exhaustion --api-url http://api:8000 $(if $(BASE_TIME),--base-time $(BASE_TIME),)

scenario-cleanup: env
	@test -n "$(BASE_TIME)" || (echo "Usage: BASE_TIME=2026-10-22T23:00:00Z make scenario-cleanup" && exit 1)
	$(COMPOSE) run --rm --no-deps api python -m scripts.run_scenario db_pool_exhaustion --api-url http://api:8000 --base-time $(BASE_TIME) --cleanup

clean-web:
	rm -rf $(WEB)/dist $(WEB)/coverage
