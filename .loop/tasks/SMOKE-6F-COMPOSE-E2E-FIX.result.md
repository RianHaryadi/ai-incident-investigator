STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.
- Read `.loop/tasks/SMOKE-6-REREVIEW.review.md` issues 1 and 4.

## FILES CHANGED

- `infra/docker-compose.yml`
  - Added local-only `scenario-api` under profile `scenario`.
  - Same dev image/build and DB, no published port.
  - Exact synthetic registry: `/app/scenarios/bad_deploy.yaml`.
  - Local webhook TicketProvider, mock LLM/model/mode, auto-investigation disabled, Telegram/generic webhook empty.
  - Ingest/operator values inherited like local API.
  - Depends on healthy DB and healthy alert collector; same `/health/ready` probe.
  - Alert collector moved under profile `scenario` so normal stack stays unchanged.
- `Makefile`
  - `bad-deploy` now builds scenario-api/collector, starts DB+collector, migrates, builds/waits dedicated API, then runs one-off verifier against `http://scenario-api:8000` and internal collector URL.
  - Added `bad-deploy-down`, removing only scenario-api and alert-collector containers; DB and DB volume remain.
  - Existing injection-safe validation/quoting preserved.
- `README.md`
  - Exact Docker-only zero-to-E2E command, dedicated local API explanation, no normal API/pilot/deploy, teardown command, cleanup history limitation.
- `apps/api/tests/test_make_scenario_targets.py`
  - Pins full bootstrap command sequence, dedicated API URL, internal collector URL, and targeted teardown.
- `apps/api/tests/test_compose_scenario_api.py` (new)
  - Pins profile, environment, no host port, health dependencies/check, and Compose config validity.
- `.env.example`
  - No new variable needed for this fix; existing Step 6 docs/env edits preserved.
- `.loop/tasks/SMOKE-6F-COMPOSE-E2E-FIX.result.md`

Production Compose untouched.

## RED

New contract tests against previous wiring:

```text
3 failed, 7 passed
```

Failures proved:

```text
--profile scenario up -d db alert-collector missing
bad-deploy-down target missing
KeyError: 'scenario-api'
```

Reviewer RED also proved normal API used `config/services.yaml`, excluding synthetic service and making smoke detection insufficient.

## GREEN

Host contract suite:

```text
..........                                                               [100%]
10 passed in 0.58s
```

Config/check gates:

```text
docker compose --env-file .env.example -f infra/docker-compose.yml --profile scenario config -q  PASS
python scripts/check_prod_config.py                                                         OK
git diff --check scoped                                                                    PASS
```

Production checker output:

```text
OK: production compose + image checks passed
```

## E2E

Inventory before run showed existing normal `api` and `db`; normal API stayed running and untouched.

First real target run found real configuration conflict: ambient `.env` had auto-investigation enabled, causing verifier POST to receive `409 INVESTIGATION_IN_PROGRESS`. Dedicated service now explicitly sets `INVESTIGATION_AUTO_TRIGGER=false`.

Task telemetry from failed timestamp was cleaned using existing synthetic identity/window cleanup. Second run:

```bash
make bad-deploy BASE_TIME=2025-12-03T13:00:00Z
```

Exit code: `0`.

Observed real Compose sequence:

- scenario API + collector images built from current checkout;
- DB healthy;
- collector healthy;
- Alembic upgrade completed;
- dedicated `scenario-api` created and healthy;
- deployment and failure metrics accepted;
- smoke incident created;
- ticket create/update/resolve POSTs returned 200;
- mock investigation returned 202 then completed;
- recovery metric accepted;
- configured clear detections returned 200;
- resolved incident GET returned 200.

Collector `/events` contained target incident lifecycle with exactly one `create`, optional `update`, one `resolve`, and same non-empty idempotency key across target events. Output also contained earlier task-attempt events in same task volume; verifier filters by incident ID, so success came from target run only.

Cleanup:

```bash
make bad-deploy-down
```

Removed only `scenario-api` and `alert-collector`. Existing normal API and DB remained running. Exact task collector volume `ai-incident-investigator_alert_collector_data` removed afterward. DB volume preserved.

## NOTES

- `scenario-api` uses only synthetic `.invalid` registry. Smoke runner service is not started, so no pilot URL can be contacted.
- No host port on scenario API. Runner reaches it only as `http://scenario-api:8000` on Compose network.
- Target requires only Docker and root `.env` created by existing `make env`; it performs DB start, migration, image build, health wait, and E2E itself. No manual API restart/env edit.
- `bad-deploy-down` does not run Compose `down`, does not remove DB, and does not remove DB volume.
- No external HTTP, real secrets, production/shared DB, deploy, git mutation, stage, commit, push, or Hermes-Office access.
