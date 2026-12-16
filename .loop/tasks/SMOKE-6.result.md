STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.
- Read `.loop/tasks/SMOKE-6-AUDIT.result.md`, then revalidated current Steps 3–5 at commits `b9727d7`, `0ab1447`, and `b771c87`.

## FILES CHANGED

- `scripts/run_scenario.py`
  - Added minimal `bad_deploy` scenario dispatch without changing DB-pool generation.
  - Generates one deployment, two ordered critical-tier `smoke_check_failed=1` points, and one later pass point.
  - Added recovery metric ingestion and optional `--verify` orchestration: detection, mock investigation polling, configured clear cycles, resolved incident verification.
- `scenarios/bad_deploy.yaml`
  - Synthetic local-only service and registry entry; mandatory `expect_json` body assertion; never added to production `config/services.yaml`.
- `apps/api/tests/test_scenario_bad_deploy.py`
  - Determinism, exact metric labels/units/order, ground-truth isolation, DB-pool compatibility, real FastAPI/PostgreSQL detection/evidence/investigation/ticket/auto-resolve sequence.
- `scripts/alert_collector.py`
  - Added local `/health`, `/events`, ticket-compatible response, JSONL capture. Does not log request headers or secrets.
- `apps/api/tests/test_alert_collector.py`
  - Real local HTTP handler coverage for health, capture, ticket response, and inspection.
- `infra/docker-compose.yml`
  - API image now explicitly tagged so collector uses the built image.
  - Collector gets healthcheck and persistent writable named volume at image-owned `/var/lib/investigator-smoke`.
- `Makefile`
  - Parameterized `SCENARIO`; added guarded `bad-deploy` target with `--verify`; preserved explicit cleanup `BASE_TIME` guard.
- `README.md`
  - Added short smoke registry assertions, intervals/thresholds, local ticket/mock env, collector endpoints, bad-deploy run/cleanup commands, and cleanup limitation.
- `.env.example`
  - Added missing existing `SMOKE_*` settings. Ticket variables were already present and unchanged.
- `apps/api/app/providers/llm/mock.py`, `apps/api/tests/test_llm_mock.py`
  - Added deterministic meaningful cause `deployment_failed_smoke_checks` for `smoke_check_failed`.
- `.loop/tasks/SMOKE-6.result.md`

Unrelated `.loop/state.md`, `eval/results/latest.json`, log-forwarder/client files were not edited.

## RED

1. Scenario RED:

```text
ScenarioError: scenario file not found: scenarios/bad_deploy.yaml
AttributeError: GeneratedTelemetry has no attribute recovery_metrics
2 failed
```

2. Collector RED:

```text
urllib.error.HTTPError: HTTP Error 501: Unsupported method ('GET')
1 failed
```

3. E2E RED iterations exposed real integration defects, then fixtures/wiring were fixed:
   - detection window excluded second failure;
   - future fixed timestamp violated resolved-after-started DB constraint;
   - collector named volume was root-owned, causing `PermissionError` on JSONL append;
   - collector received create/update/resolve events, not only create/resolve.

No detection, correlation, TicketProvider, migration, model, schema, production Compose, or scheduler source was changed to hide failures.

## GREEN

Focused new + compatibility suite:

```text
17 passed, 1 warning in 11.03s
```

Relevant smoke/ticket/detection/investigation/lifecycle suite:

```text
113 passed, 1 warning in 44.26s
```

Final focused old+new scenario/ticket/smoke suite after checkpoint:

```text
69 passed, 1 warning in 28.56s
```

Full backend suite:

```text
289 passed, 1 skipped, 1 warning in 88.31s
```

Eval tests:

```text
16 passed in 0.18s
```

Build/config gates:

```text
docker compose ... build api                         PASS
docker build --target runtime ...                    PASS
docker compose ... local config -q                   PASS
docker compose ... production config -q placeholders PASS
python scripts/check_prod_config.py                  OK
git diff --check (owned files)                       PASS
apps/api/uv.lock absent                              PASS
```

Warning is existing Starlette/httpx deprecation, not new failure.

## E2E

### Automated DB/API E2E — PASS

`test_bad_deploy_full_api_sequence` uses real FastAPI endpoints, real disposable PostgreSQL, real detector/correlation/investigation services, offline mock LLM, real webhook provider over local loopback HTTP, and local collector. Proven sequence:

1. deployment + two failures ingested;
2. one `smoke_check_failed` incident created;
3. exactly two metric evidence rows and one deployment evidence row linked;
4. mock investigation completed and API detail exposed deployment evidence;
5. ticket create delivered and ticket ID persisted;
6. pass ingested;
7. three configured clear cycles run;
8. incident auto-resolved;
9. resolve delivered with same idempotency key; no second create event.

### Real disposable Compose-network probe — partial

Real local DB/API/collector containers were built and started. Healthchecks passed. Scenario runner reached real API over Docker network and completed ingest/detection/investigation/auto-resolve. Initial attempt used the running API's production registry, correctly rejected synthetic service. Isolated API with scenario registry completed pipeline, but collector write initially failed because its new volume path was not image-owned. Compose was corrected to mount collector data at writable image-owned `/var/lib/investigator-smoke`; direct API-container-to-collector POST then returned:

```text
200 {"ticket_id": "LOCAL-manual", "ticket_url": "/tickets/LOCAL-manual"}
{"events": [{"incident_id": "manual", "event": "create", "idempotency_key": "x"}]}
```

Watcher checkpoint ended before rerunning whole real-container scenario from clean data after this last collector-volume fix. Automated real DB/API integration remains full sequence proof; exact Compose rerun is coverage limit, not claimed complete.

No external/pilot URL was contacted. No deploy occurred.

## ASSUMPTIONS

- `bad_deploy` scenario file intentionally doubles as detection's local registry. It contains one synthetic critical service and one check; runner derives deterministic telemetry fields from it.
- Default critical failure threshold is pinned to 2 by scenario validation. If threshold policy changes, scenario must change with its test.
- Generic engine counts clear detection runs, not distinct pass samples; E2E repeats same clear window exactly configured `DETECTION_AUTO_RESOLVE_CLEARS` times.
- Ticket updates between create and resolve are allowed. Assertion requires one create, one resolve, and same idempotency key across every event.
- Cleanup remains service/environment/window scoped and deletes telemetry/deployment only. Incident, investigation, service, and ticket history remain. Synthetic identity prevents collision with real services; cleanup is not run-ID exact.
- Fixed demo time uses 2025 to remain before wall-clock resolution and satisfy DB lifecycle constraint.

## NOTES

- No commit, stage, push, deploy, shared/prod DB access, real secret read/print, Hermes-Office access, or external HTTP.
- Production Compose untouched and remains collector-free.
- Frontend unchanged; web tests/build not run.
- Existing unowned dirty files preserved.
