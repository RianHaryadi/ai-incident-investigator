# FOLLOWUP-1 — version baseline state

Load `test-driven-development` and `systematic-debugging` first through Hermes Brain MCP. Repo branch must be `feat/smoke-monitoring`.

User contract: first observed version when state is empty is stored as baseline and MUST NOT POST `/deployments`. Same version no deployment. Changed version exactly one deployment and state advances only after accepted post. Corrupt state file behaves as empty: baseline rewrite, no deployment.

OWN only:
- `scripts/run_smoke.py` only if current behavior violates contract
- `apps/api/app/smoke/probe.py` only if VersionStore needs minimal fix
- `apps/api/tests/test_smoke_runner.py`
- `.loop/tasks/FOLLOWUP-1.result.md`

Forbidden: other source/tests/config/Compose/docs, unrelated dirty files, stage/commit/push/deploy, pilot/external HTTP, shared/prod DB, secrets, Hermes-Office.

Work:
1. Trace exact current flow with file:line evidence before edit: VersionStore load/get/set and `handle_version` branch.
2. Inventory current tests. Ensure four explicit behavior tests exist and use MockTransport/Recorder: empty state, same version, changed version, corrupt JSON state. Each must assert deployment request count and persisted state content. Existing tests may be strengthened; do not duplicate equivalent coverage.
3. If corrupt-state test is missing, write it RED only if current behavior does not meet a stronger needed contract. If current behavior already passes all requirements, add the missing regression test and report that implementation was unchanged; a test-only commit is valid. Do not invent a behavior change to manufacture RED.
4. Corrupt state means invalid JSON. Baseline call must replace corrupt content atomically with valid JSON containing observed version and must not call deployments. Do not rename/delete corrupt file unless required.
5. Run focused smoke runner tests, then `make test` and `make build`; every gate must be green. Rebuild dev image before container tests because source is COPY-based. Run scoped diff check.
6. Commit only owned source/test paths, never `.loop/*` or unrelated dirty files. Commit message `test: lock smoke version baseline behavior` if test-only, otherwise `fix: baseline smoke version state safely`. No push/deploy.
7. Artifact first line `STATUS: done|blocked`; include SKILLS LOADED, FILES CHANGED, COMMIT, CURRENT FLOW with file:line, RED/GREEN, full gate results, NOTES. Print REPORT_READY then end.