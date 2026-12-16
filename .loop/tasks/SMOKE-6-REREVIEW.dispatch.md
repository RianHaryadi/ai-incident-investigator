# SMOKE-6 final re-review after fix wave

Load `requesting-code-review` and `security-audit`. Read prior `.loop/tasks/SMOKE-6-REVIEW.review.md`, plus fix artifacts `SMOKE-6A-FIX.result.md`, `SMOKE-6B-FIX.result.md`, `SMOKE-6C-FIX.result.md`. Worker claims are self-report. Current lead gate: API build PASS; backend 339 passed, 2 skipped; web 14 passed + build; eval 16; local/prod Compose and prod checker PASS.

Allowed write only `.loop/tasks/SMOKE-6-REREVIEW.review.md`. No source edits/git mutation/external HTTP/pilot/deploy/push/secrets/shared-prod DB/Hermes-Office. Disposable local Compose/DB/HTTP allowed. Review current uncommitted Step 6 scope only.

Reproduce and close every prior item:
1 HIGH CLI verify: cannot succeed without deployment evidence, ticket_id, exactly one create, resolve, same non-empty key; collector errors fail. Confirm actual Make bad-deploy passes collector URL and CLI uses it.
2 HIGH Make injection: reviewer payloads inert/rejected, no command execution. Review test quality; Make dry-run must not itself mask a shell payload.
3 HIGH registry: real parse_registry, mandatory content assertion, exact synthetic identity, public/pilot URL/userinfo/path rejected, base URL never requested.
4 HIGH collector: only strict paths, bounded Content-Length/body/events, malformed/corrupt safe, required fields/event allowlist, no payload/header/secret logs.
5 MEDIUM Compose clean build: collector own build, non-root volume writable, healthy from clean target. Production absent.
6 MEDIUM clear: Settings source, 1..10, total deadline; no billion loop. Confirm API Settings cache aligns under real Compose env.
7 MEDIUM test server cleanup in finally.
8 MEDIUM scenario path traversal rejected.

New seam checks:
- Collector returns at most 100 events but runner allows max 500; ensure no false success/false failure and ticket lifecycle survives unrelated events. At least filter by incident and fail if target dropped.
- Scenario registry path used by actual detection in Make/Compose. Real production API container normally has config/services.yaml; confirm bad-deploy command supplies/uses scenario registry, otherwise detection cannot find synthetic service. This was a prior partial-Compose defect.
- Required local env: Ticket provider webhook URL must point to collector and mock LLM enabled for Make E2E. Confirm target supplies them to API runtime or docs require restart/recreate; runner CLI args alone cannot change already-running API settings.
- `make bad-deploy` clean-stack semantics: API must be up/healthy and migrations applied; determine whether target itself guarantees prerequisites or accurately documents them.
- Full real disposable local Compose E2E after final volume fix. Use task-owned project name/volumes if possible; never pilots. Prove create/deployment/investigation/resolve/same key from CLI exit 0 and collector events. Clean resources.
- Make contract test: host executes 7; container skip acceptable only because Makefile absent, and full backend sees explicit skip.
- `apps/api/uv.lock` absent; no generated junk.
- Run targeted tests/repros, prod checker/Compose/diff check. No need full backend again unless defect suspected.

Fail closed. Stop at first decisive blocker and list unreviewed under limits. Artifact first line `VERDICT: PASS|FAIL`, then EVIDENCE / ISSUES / COVERAGE LIMITS with file:line and repro. Print REPORT_READY, end.