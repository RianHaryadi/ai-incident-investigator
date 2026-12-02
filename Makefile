SHELL := /bin/bash
# --env-file .env makes Compose interpolate ${...} from the repository
# root .env. Without it Compose reads the project directory (infra/), so
# API_PORT and friends silently fall back to their defaults.
COMPOSE := docker compose --env-file .env -f infra/docker-compose.yml
WEB := apps/web

.DEFAULT_GOAL := help

SCENARIO ?= db_pool_exhaustion
BASE_TIME ?=
override export SCENARIO := $(value SCENARIO)
override export BASE_TIME := $(value BASE_TIME)

ifneq ($(filter scenario scenario-cleanup bad-deploy,$(MAKECMDGOALS)),)
ifeq ($(filter $(value SCENARIO),db_pool_exhaustion bad_deploy),)
$(error SCENARIO must be one of: db_pool_exhaustion, bad_deploy)
endif
endif

.PHONY: help env config build up down migrate logs ps test test-api test-api-file test-eval eval test-web build-web install-web shell-api clean-web validate-scenario-args validate-cleanup-args scenario scenario-cleanup bad-deploy bad-deploy-down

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
	@echo "  make scenario       Ingest SCENARIO=db_pool_exhaustion (BASE_TIME=... optional)"
	@echo "  make bad-deploy BASE_TIME=2025-12-03T12:00:00Z"
	@echo "  make bad-deploy-down  Stop/remove local scenario API + collector"
	@echo "  make scenario-cleanup SCENARIO=... BASE_TIME=..."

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

validate-scenario-args:
	@case "$$SCENARIO" in db_pool_exhaustion|bad_deploy) ;; *) echo "SCENARIO must be one of: db_pool_exhaustion, bad_deploy" >&2; exit 2;; esac
	@if [ -n "$$BASE_TIME" ]; then python -c 'import datetime,os; value=os.environ["BASE_TIME"]; parsed=datetime.datetime.fromisoformat(value.replace("Z", "+00:00")); assert parsed.tzinfo is not None' || { echo "BASE_TIME must be timezone-aware ISO-8601" >&2; exit 2; }; fi

validate-cleanup-args: validate-scenario-args
	@test -n "$$BASE_TIME" || { echo "BASE_TIME is required" >&2; exit 2; }

scenario: env validate-scenario-args
	@if [ -n "$$BASE_TIME" ]; then \
		$(COMPOSE) run --rm --no-deps api python -m scripts.run_scenario "$$SCENARIO" --api-url http://api:8000 --base-time "$$BASE_TIME"; \
	else \
		$(COMPOSE) run --rm --no-deps api python -m scripts.run_scenario "$$SCENARIO" --api-url http://api:8000; \
	fi

bad-deploy: env
	@test -n "$$BASE_TIME" || { echo "Usage: BASE_TIME=2025-12-03T12:00:00Z make bad-deploy" >&2; exit 2; }
	@$(MAKE) --no-print-directory validate-cleanup-args SCENARIO=bad_deploy BASE_TIME="$$BASE_TIME"
	$(COMPOSE) --profile scenario build scenario-api alert-collector
	$(COMPOSE) --profile scenario up -d db alert-collector
	$(COMPOSE) --profile scenario run --rm scenario-api alembic upgrade head
	$(COMPOSE) --profile scenario up -d --build --wait scenario-api
	$(COMPOSE) --profile scenario run --rm --no-deps scenario-api python -m scripts.run_scenario bad_deploy --api-url http://scenario-api:8000 --base-time "$$BASE_TIME" --verify --collector-url http://alert-collector:8099

bad-deploy-down:
	$(COMPOSE) --profile scenario rm -f -s scenario-api alert-collector

scenario-cleanup: env validate-cleanup-args
	$(COMPOSE) run --rm --no-deps api python -m scripts.run_scenario "$$SCENARIO" --api-url http://api:8000 --base-time "$$BASE_TIME" --cleanup

clean-web:
	rm -rf $(WEB)/dist $(WEB)/coverage
