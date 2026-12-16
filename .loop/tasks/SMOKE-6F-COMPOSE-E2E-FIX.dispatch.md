# SMOKE-6F zero-to-E2E dedicated Compose wiring

Load `test-driven-development`. Read `.loop/tasks/SMOKE-6-REREVIEW.review.md` issues 1 and 4. Preserve current Step 6.

OWN only:
- `infra/docker-compose.yml`
- `Makefile`
- `README.md`
- `.env.example` only if contract truly needs a new var
- `apps/api/tests/test_make_scenario_targets.py`
- one new minimal Compose contract test only if needed
- `.loop/tasks/SMOKE-6F-COMPOSE-E2E-FIX.result.md`

Do not edit runner/scenario/collector/app source/config/services.yaml/other tests/prod Compose/unrelated files. No git commit/stage/push/deploy/pilot/external HTTP/secrets/shared-prod DB/Hermes-Office.

Decision: add dedicated local-only Compose service `scenario-api` (profile `scenario`) instead of mutating/recreating normal `api`. It uses same API dev image/build and DB, no host port, internal hostname `scenario-api`, and explicit env:
- `SMOKE_REGISTRY_PATH=/app/scenarios/bad_deploy.yaml`
- `TICKET_PROVIDER=webhook`
- `TICKET_WEBHOOK_URL=http://alert-collector:8099/tickets`
- `LLM_PROVIDER=mock`, `LLM_MODEL=mock-model`, mock mode valid
- alert Telegram/generic webhook disabled/empty so no external delivery
- required DATABASE/INGEST/OPERATOR values inherited exactly like local api
It depends on healthy DB and healthy alert-collector; has same API healthcheck. Local only, production untouched.

TDD requirements:
1. Contract tests RED against current Compose/Make. Prove scenario-api profile, exact registry path, local ticket/mock env, no published port, healthy dependencies; Make target points runner to `http://scenario-api:8000`.
2. `make bad-deploy` must zero-to-E2E from clean local project state: `up -d db alert-collector`, run `alembic upgrade head`, `up -d --build --wait scenario-api`, then one-off runner with `--api-url http://scenario-api:8000 --verify --collector-url http://alert-collector:8099`. Use profile correctly. Do not use normal API. Preserve BASE_TIME validation/injection safety.
3. Add `bad-deploy-down` or exact documented cleanup command that removes only scenario-api/collector task resources, not DB volume by default. Existing telemetry cleanup limitation stays clear.
4. README exact zero-to-E2E command and prerequisite Docker only; target itself handles DB/migration/API health. Explain dedicated local API and no pilot call/deploy. Do not require manual env edit/restart. Remove stale instructions contradicting target.
5. Real disposable Compose E2E mandatory. Use isolated project name/env or safely stop task-owned scenario services. Do not contact pilot: scenario-api registry only synthetic `.invalid`; smoke service itself need not run. Start clean enough to prove no pre-existing image/service assumption, run Make-equivalent target, verify command exit 0 and `/events` create+resolve same key. Then remove scenario-api/collector and task volumes/containers; preserve unrelated normal stack. If Make hardcodes project, use current local stack only after inventory and clean task-owned telemetry; record limitation.
6. Run host Make tests, local Compose config, prod checker, scoped diff check. No production Compose edit.

Artifact first line `STATUS: done|blocked`, skills/files/RED/GREEN/E2E/notes exact output. Print REPORT_READY, end.