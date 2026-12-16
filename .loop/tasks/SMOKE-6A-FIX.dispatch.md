# SMOKE-6A fix: scenario CLI, registry boundary, lifecycle verification

Load `test-driven-development` first. Read `.loop/tasks/SMOKE-6-REVIEW.review.md`. Existing Step 6 files are partial; preserve and fix, do not redesign.

OWN only:
- `scripts/run_scenario.py`
- `scenarios/bad_deploy.yaml`
- `apps/api/tests/test_scenario_bad_deploy.py`
- `.loop/tasks/SMOKE-6A-FIX.result.md`

Do not edit collector, Compose, Makefile, README/env, app services/providers/config, other tests, dirty unrelated files. No git action/external HTTP/deploy/secrets/shared-prod DB/Hermes-Office.

Shared contract with other workers:
- CLI option `--collector-url`; for `--verify` it is REQUIRED (direct arg or `SCENARIO_COLLECTOR_URL` env), normalized base URL for collector.
- Collector exposes strict `GET /events` => `{"events":[ticket payload objects...]}` and strict `POST /tickets`.
- Make worker will pass `--collector-url http://alert-collector:8099`.

Strict TDD, one RED→GREEN per behavior:
1. Fix review HIGH #1. `verify_bad_deploy` must fail unless investigation detail contains deployment evidence; incident has non-empty ticket_id; collector events for this incident include exactly one create and at least one resolve, first=create/last=resolve, no duplicate create, every event idempotency_key is same non-empty string. Query collector via supplied URL after incident known. Network/status/JSON errors become useful `ScenarioError`; bounded requests. Current fake-client repro with no tickets must fail. Full API E2E must prove CLI verifier path, not duplicate assertions around manual endpoint calls.
2. Fix HIGH #3. Parse `bad_deploy.yaml` through the real smoke registry loader/models from `app.smoke.registry`, preserving mandatory content assertion. Then enforce exact synthetic identity and local-only base URL: allow localhost/loopback or reserved `.invalid`, reject pilot/public host, userinfo, non-http(s). Scenario file should use reserved safe host and remain one critical service/check. No call to that URL.
3. Fix MEDIUM #6. Read clear threshold through `get_settings().detection_auto_resolve_clears`, not raw `os.environ`; require 1..10 and enforce an overall verification deadline. Keep API/runner settings aligned in tests. No billion-loop.
4. Fix MEDIUM #7. Wrap collector test server lifecycle in `try/finally`; failed assertions cannot leak thread/socket.
5. Fix MEDIUM #8. Scenario ID allowlist `[a-z0-9_]+`; resolve path and prove it remains under scenarios dir. Reject `../outside`, slash/backslash, absolute paths.
6. Preserve deterministic generator, db_pool behavior, cleanup scope, timezone order, ground-truth isolation. Do not weaken assertions.
7. Test CLI parser requires collector URL only at runtime with `--verify`; dry-run and old scenario unaffected. Add failure tests for no events, missing deployment evidence, mismatched keys, duplicate create, zero ticket ID, invalid registry URL/assertion, path traversal, clear threshold >10.

Run focused scenario old+new tests and exact reviewer repros. Write artifact first line `STATUS: done|blocked`, include skills/files/RED/GREEN/notes with exact counts. Print REPORT_READY then end.