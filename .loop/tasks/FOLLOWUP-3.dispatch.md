TASK: Poin 3 — SMOKE_DEADMAN_URL

WAJIB load `test-driven-development` FIRST. Audit complete; read `.loop/tasks/FOLLOWUP-3-AUDIT.result.md`. Do not repeat broad audit.

Branch `feat/smoke-monitoring`. Shared dirty tree. Preserve unrelated files. No push/deploy/external HTTP.

Owned files only:
- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`
- `infra/docker-compose.prod.yml`
- `.env.example`
- `.loop/tasks/FOLLOWUP-3.result.md`

Contract:
1. Env `SMOKE_DEADMAN_URL`; unset/blank disables.
2. GET exactly once after each successful cycle. Successful means scheduled probe/version work did not raise AND metric batch POST returned success. No ping if metrics rejected/transport failed or cycle raised.
3. Best-effort, explicit timeout <=3 seconds. Failure never exits loop.
4. Logs only HTTP status or exception class. Never URL, query token, headers, response body, or `str(exc)`.
5. Normal state/version/ingest behavior unchanged.
6. Local compose already uses env_file; prod compose propagates optional env. `.env.example` contains blank documented value only.
7. Tests use MockTransport only; no real/pilot URL.

TDD tests minimum: disabled zero request; GET success and timeout; HTTP/transport failure secret-safe; cycle pings once after metric success; no ping on metric failure; no ping on raised cycle; settings reads env.

Run focused tests, then `make test` repeatedly until one full run is green; if order-dependent failure occurs, diagnose without changing unrelated behavior and rerun cleanly. Run `make build`. Commit only exact owned source/test/config files, never `.loop/*` or unrelated dirty files. Message: `feat: add smoke runner dead-man ping`. No push/deploy.

Artifact `.loop/tasks/FOLLOWUP-3.result.md`, first line `STATUS: done|blocked`; sections SKILLS LOADED / FILES CHANGED / COMMIT / BEHAVIOR / RED-GREEN / GATES / ASSUMPTIONS. Exact test counts. Print REPORT_READY then end.