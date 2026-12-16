TASK: Round 2 poin 3 — per-check isolation

WAJIB load `test-driven-development` FIRST. Audit complete; read `.loop/tasks/ROUND2-3-AUDIT.result.md`. Do not repeat broad audit.

Branch `feat/smoke-monitoring`. Shared dirty tree. Preserve unrelated files. No push/deploy/external/pilot HTTP.

DECISION fixed:
- Add narrow `try/except Exception` around each check's `_probe` + `handle_version` in `run_cycle`.
- On exception, log safe service/environment/check identifiers and ONLY `type(exc).__name__`; never `str(exc)`, repr, URL/body/header/token/traceback.
- Omit exceptional check from `results` and metrics; do not fabricate closed probe reason. Continue remaining checks.
- One metric batch still posts sibling check metrics and heartbeat when due. If all checks exception and heartbeat is throttled/not due, empty batch remains skipped under poin 2 semantics.
- Batch/deadman failures outside per-check work remain cycle-level.

Owned files only:
- scripts/run_smoke.py
- apps/api/tests/test_smoke_runner.py
- .loop/tasks/ROUND2-3.result.md

TDD tests:
1. first `_probe` raises, second check metrics posted once; exceptional absent.
2. first `handle_version` raises, second check metrics posted once.
3. exception message containing URL/token absent; safe IDs + type name present.
4. no new reason fabricated.
5. all checks exception with heartbeat due => heartbeat-only batch posted once.
6. sibling success permits existing deadman only after successful batch.
Use MockTransport/fakes only.

Run focused runner tests, `make test` full green, `make build`. Commit exact owned source/test files only, never `.loop/*` or unrelated dirty files. Commit message `fix: isolate smoke check failures`. Artifact first line STATUS: done|blocked; sections SKILLS LOADED / FILES CHANGED / COMMIT / BEHAVIOR / RED-GREEN / GATES / ASSUMPTIONS. Print REPORT_READY and end turn.