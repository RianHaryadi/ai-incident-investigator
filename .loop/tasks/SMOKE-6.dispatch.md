# SMOKE-6 — bad_deploy scenario, local ticket E2E, docs

Load `test-driven-development` first via Hermes Brain MCP; artifact must name it. Read `.loop/tasks/SMOKE-6-AUDIT.result.md`, but revalidate current code because Steps 3–5 now landed. Branch `feat/smoke-monitoring`; Step 5 is commit `b771c87`.

## Goal
Implement user Step 6 end-to-end: deterministic `bad_deploy` scenario causes new deployment + consecutive smoke failures, one smoke incident linked to deployment, offline mock investigation, ticket webhook delivered to local `alert-collector`, later pass and configured clear cycles auto-resolve incident, resolve ticket update uses same idempotency key. Add concise README docs for running, `services.yaml`, smoke/ticket env.

## Owned source
- `scripts/run_scenario.py`
- `scenarios/bad_deploy.yaml`
- `apps/api/tests/test_scenario_bad_deploy.py`
- minimal existing scenario test only when compatibility requires it
- `scripts/alert_collector.py`
- `apps/api/tests/test_alert_collector.py`
- `infra/docker-compose.yml`
- `Makefile`
- `README.md`
- `.env.example` only for missing smoke variables; ticket vars already committed
- `apps/api/app/providers/llm/mock.py` plus its existing test only if needed for a meaningful deterministic smoke hypothesis
- `.loop/tasks/SMOKE-6.result.md`

Forbidden: production Compose, migrations/models/schema/detection/correlation/TicketProvider source, generated OpenAPI/web, unrelated dirty files, `.loop/state.md`, eval outputs, external URLs/HTTP, real secrets, shared/prod DB, deploy/push, Hermes-Office, stage/commit.

## Decisions
- One runner, no framework/new dependency. Dispatch scenario-specific validation/generation/execution by scenario ID or minimal kind.
- Existing `db_pool_exhaustion` behavior and tests remain unchanged.
- `bad_deploy` uses dedicated synthetic service/environment and local registry fixture/config. Never add synthetic service to production `config/services.yaml`; never contact pilot URLs.
- Use fixed timezone-aware timestamps and actual tier threshold. Default critical threshold 2 is acceptable when scenario-owned registry pins tier critical.
- Ground truth never enters HTTP payload.
- Ticket collector local only. Configure `TICKET_PROVIDER=webhook`, internal URL to collector, mock LLM. Do not alter generic Telegram/webhook behavior.
- Collector must be runnable in local Compose from real built image; add healthcheck/persistent local output or safe inspection endpoint only if minimum E2E needs it. Production must remain collector-free.
- Do not fake incident/investigation/ticket results. Scenario must call real local API endpoints and verify returned state. Tests may use ASGI/httpx/mock transport and disposable PostgreSQL; no live network.
- Respect actual auto-resolve threshold from config; pass point breaks streak. Repeated clear detection cycles are acceptable because existing engine counts runs, not distinct samples.
- Cleanup stays synthetic identity + explicit window. Do not broaden deletion. State incident cleanup limitation plainly.

## Vertical TDD
1. RED→GREEN loader/generator: `bad_deploy.yaml`, deployment then ordered fail points and later pass; units/labels exact; deterministic; no ground truth; old scenario unchanged.
2. RED→GREEN orchestration: ingest failing phase, run detection, require created `smoke_check_failed` incident and linked deployment via investigation evidence/API-visible route, start/poll mock investigation, observe ticket create locally, ingest pass, run clear cycles, require auto-resolved, observe ticket resolve with same idempotency key. Use bounded polls/timeouts and useful `ScenarioError`.
3. RED→GREEN collector response/capture/health if required. Ticket webhook receives create/update/resolve payloads safely. No secret/header logging.
4. RED→GREEN Compose/Make local contract. Fix alert-collector image mismatch; make scenario parameterizable or add explicit bad-deploy target. Preserve cleanup guard.
5. README: short exact run command, `config/services.yaml` assertions including mandatory content assertion, pilot/TODO note already in YAML, intervals/thresholds, smoke/ticket env. No claim deploy performed.

## Acceptance
- Focused new tests demonstrate full sequence and exact ticket idempotency identity.
- Existing db_pool scenario tests green.
- Relevant ticket/smoke/detection/investigation/collector tests green.
- Full backend and eval green; `make build` or equivalent image build green; production checker and both Compose configs green; web tests/build only if changed (should not).
- A real disposable local Compose E2E is preferred. If external network or environment makes it impossible, do not fabricate: artifact says exact coverage limit, while DB/API integration test must still prove sequence.
- `git diff --check` green. No unowned generated lockfile/cache.

Artifact first line `STATUS: done|blocked`, sections `SKILLS LOADED / FILES CHANGED / RED / GREEN / E2E / ASSUMPTIONS / NOTES`. Print `REPORT_READY: .loop/tasks/SMOKE-6.result.md`, then end.