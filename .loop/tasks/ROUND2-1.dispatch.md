TASK: Round 2 poin 1 — versi dari respons gagal

WAJIB load `test-driven-development` FIRST. Branch `feat/smoke-monitoring`. Shared dirty tree; preserve unrelated files. No push/deploy/external/pilot HTTP.

Owned files only:
- apps/api/app/smoke/probe.py
- scripts/run_smoke.py only if current handle_version flow needs change
- apps/api/tests/test_smoke_probe.py
- apps/api/tests/test_smoke_runner.py
- .loop/tasks/ROUND2-1.result.md

Contract:
1. In `_result_from_response`, parse `version_json_path` best-effort from response JSON BEFORE status/body assertions. Non-JSON means None.
2. Every response-derived `ProbeResult`, including `bad_status`, `bad_redirect`, `assertion_failed`, carries extracted version. Transport/timeout stays None.
3. `run_cycle` must call `handle_version` for failed results with version, as current path appears to do. Changed version posts exactly one `/deployments`, then immediate recheck. First version stays baseline only. No version never touches state.
4. Tests through real probe + run_cycle/MockTransport:
   - prior state 1.0, health returns 503 body `{"version":"2.0"}` => exactly one deployment event then recheck; final metric reflects recheck result.
   - expected-status response with assertion failure and changed version => exactly one deployment event then recheck.
   - first failed response with version => baseline, no deployment.
   - failed/non-JSON or no path => no state touch/deployment.
5. Strict TDD: RED first on bad-status version extraction and assertion-failed case.
6. Run focused probe+runner tests, then `make test` one full green run, then `make build`.
7. Commit exact owned product/test files only; never `.loop/*` or unrelated dirty files. Commit message `fix: track versions from failed smoke responses`.
8. Report artifact first line `STATUS: done|blocked`; sections SKILLS LOADED / FILES CHANGED / COMMIT / BEHAVIOR / RED-GREEN / GATES / ASSUMPTIONS. Print REPORT_READY and end turn. Do not start next item.