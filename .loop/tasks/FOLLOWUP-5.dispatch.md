TASK: Poin 5 — `python -m scripts.run_smoke --once --no-ingest`

WAJIB load `test-driven-development` FIRST. Audit complete; read `.loop/tasks/FOLLOWUP-45-AUDIT.result.md`, bagian CLI. Do not repeat broad audit.

Branch `feat/smoke-monitoring`. Shared dirty tree. Preserve unrelated files. No push/deploy/external HTTP. Jangan jalankan shipped/pilot registry; tests wajib temp registry + MockTransport.

Owned files only:
- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`
- `.loop/tasks/FOLLOWUP-5.result.md`

Contract:
1. Exact command supports `python -m scripts.run_smoke --once --no-ingest`.
2. `--no-ingest` without `--once` fails fast exit 2 before registry/state/network touch.
3. One read-only probe cycle: every registry check in order, existing retry/assertion behavior retained.
4. Print one stable line per check: service, environment, check name, PASS/FAIL, closed reason (`-` on pass), integer duration_ms. Never URL/body/header/secret.
5. Exit 0 all pass; exit 1 any fail.
6. Zero API ingest/deployment/detection/deadman calls.
7. Zero state path read/write/touch: branch before `VersionStore`; absent parent remains absent, existing sentinel bytes unchanged even when response version changes.
8. Normal `--once` and forever behavior unchanged.
9. Minimum code: small read-only cycle + formatter; no new dependency/abstraction.

Strict TDD minimum: invalid combination; pass with Hermes/Contentflow temp checks; mixed pass/fail output and exit; retry retained; absent state untouched; existing state unchanged with version; zero API requests and secret-safe output; normal compatibility.

Run focused runner tests, `make test` until one full green run, `make build`. Commit only exact owned source/test paths, never `.loop/*` or unrelated files. Commit message: `feat: add read-only smoke check mode`. No push/deploy.

Artifact first line `STATUS: done|blocked`; sections SKILLS LOADED / FILES CHANGED / COMMIT / BEHAVIOR / RED-GREEN / GATES / ASSUMPTIONS. Exact counts. Print REPORT_READY, end turn. Every failure/decision goes in artifact for orchestrator review.