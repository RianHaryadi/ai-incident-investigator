TASK: Round 3 poin 2 — implement Option A internal_error + ticket reason

USER APPROVED:
- Option A: `_probe` exception becomes a normal failed smoke observation with reason `internal_error`, counted by existing tier threshold (critical 2, standard 3).
- Ticket summary must distinguish prober error by including reason `internal_error`.

WAJIB load `test-driven-development` FIRST. Read `.loop/tasks/ROUND3-2-DESIGN.result.md`. Branch `feat/smoke-monitoring`. Shared dirty tree; preserve unrelated files including `apps/api/uv.lock`. No push/deploy/external HTTP.

Owned files only:
- apps/api/app/smoke/probe.py
- scripts/run_smoke.py
- apps/api/app/services/alerting.py
- affected tests: apps/api/tests/test_smoke_probe.py, test_smoke_runner.py, test_smoke_detection.py, test_ticket_provider.py
- .loop/tasks/ROUND3-2.result.md

Contract:
1. Add `REASON_INTERNAL_ERROR = "internal_error"` to closed `FAILURE_REASONS`.
2. Add minimal constructor/helper for failed ProbeResult from internal exception. status_code None, duration measured best-effort/nonnegative, detail may contain only exception TYPE name; metric label reason internal_error. Never message/URL/token/body/header/traceback.
3. In run_cycle `_probe` exception branch, append this result instead of omitting; continue siblings. Existing split handle_version boundary remains.
4. Detection unchanged: existing `smoke_check_failed=1` streak opens same rule/fingerprint after tier threshold; add integration test proving critical 2 internal-error observations create exactly one incident and evidence reason includes internal_error. Rule count remains 5.
5. Ticket request summary/payload must visibly include reason `internal_error` for evidence. Preserve existing failed_checks and idempotency. Prefer a compact `failure_reasons=internal_error` summary field, deduped/sorted; normal failures include their existing reasons if present. Update provider tests.
6. No migration/config/new state.

Strict TDD vertical:
- closed-set + runner metric RED first;
- detection integration RED;
- ticket summary RED;
then minimal implementation.

Run focused smoke/detection/ticket tests, `make test` full green, `make build`. Commit exact owned files only; never `.loop/*` or unrelated files. Commit message `feat: surface internal smoke probe errors`. Artifact first line STATUS: done|blocked; sections SKILLS LOADED / FILES CHANGED / COMMIT / BEHAVIOR / DETECTION / TICKET / RED-GREEN / GATES / ASSUMPTIONS. Print REPORT_READY and end turn.