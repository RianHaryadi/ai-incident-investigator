# SMOKE-6B fix: strict local collector + clean Compose build

Load `test-driven-development` first. Read `.loop/tasks/SMOKE-6-REVIEW.review.md`. Preserve current Step 6 work.

OWN only:
- `scripts/alert_collector.py`
- `apps/api/tests/test_alert_collector.py`
- `infra/docker-compose.yml`
- `.loop/tasks/SMOKE-6B-FIX.result.md`

Do not edit run_scenario/scenario/Makefile/README/env/app source/other tests/unrelated files. No git action/external HTTP/deploy/secrets/shared-prod DB/Hermes-Office.

Shared contract:
- strict `POST /tickets` receives TicketProvider JSON and returns non-empty string `ticket_id`, optional `ticket_url`.
- strict `GET /health` => `{"ok":true}`.
- strict `GET /events` => `{"events":[valid payload objects...]}`; scenario worker filters incident ID.
- Local Compose only; production remains collector-free.

Strict TDD fixes for review HIGH #4 and MEDIUM #5:
1. Only POST `/tickets`; other POST paths 404. Require numeric Content-Length 1..65536 (or another documented small cap). Missing/invalid/negative/oversize => 400/413 without reading unbounded body. Malformed JSON/non-object => 400. Require non-empty string `incident_id`, `event`, `idempotency_key`; event allowlist create/update/resolve. Never persist invalid body. No `_raw`, no `LOCAL-unknown`.
2. `/events`: missing file => empty events; parse JSONL safely with bounded recent-event count (e.g. last 100), never read unbounded whole file, reject/handle corrupt lines with deterministic structured error without crashing connection. Pick 500 fail-closed or skip corrupt lines with explicit count; tests pin decision. Only valid object events returned. Path/query parsing correct.
3. File append safe for current server concurrency. Keep `HTTPServer` single-threaded or add lock if threading; flush/fsync not required. Create parent dir safely. Never log payload, auth header, URL query secret, or body. Existing access log may log path only; `/tickets` has no secret query.
4. Compose collector must build from a clean checkout: give it same `build` definition/image as API or equivalent. `docker compose build alert-collector` must build, and `up --build alert-collector` must not rely on pre-existing local tag/API service. Runtime uid remains 10001; named volume mount uses image-owned writable path. Healthcheck uses available runtime binary. Preserve API/smoke/scheduler behavior.
5. Tests use try/finally. Add malformed length/JSON/non-object/missing fields/wrong path/oversize/missing file/corrupt JSONL/bounded events tests. Run real local server tests plus Compose config/build and a disposable collector health+POST+events probe. Remove containers/volumes created by your task.

Artifact first line `STATUS: done|blocked`, skills/files/RED/GREEN/Compose/notes exact results. Print REPORT_READY then end.