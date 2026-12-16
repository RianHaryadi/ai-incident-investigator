# SMOKE-3A — Implement probe + runner only

Load `test-driven-development` first via Hermes Brain MCP if available. Do not audit or browse broadly. Existing `.loop/tasks/SMOKE-3.dispatch.md` contains full requirements; this is narrow execution ownership.

## Owned files only
- `apps/api/app/smoke/probe.py` (existing partial; finish, do not delete)
- `scripts/run_smoke.py` (new)
- `apps/api/tests/test_smoke_probe.py` (new)
- `apps/api/tests/test_smoke_runner.py` (new only if needed)
- `.loop/tasks/SMOKE-3A.result.md`

## Forbidden
Do not edit scheduler, compose, config/registry, detection, alerting, README, other tests, git state, deploy/push, secrets, or Hermes-Office.

## Execute exact slice
1. TDD RED first with `httpx.MockTransport`, then GREEN.
2. Probe cases: pass, wrong status, HTML 200 assertion fail, timeout, redirect with redirects disabled; initial attempt + configured 2 retries; measured duration; failure reason exact closed set.
3. Metric payloads exact contract: failed boolean 1/0 labels check/status_code/duration_ms/reason; duration metric; heartbeat helper.
4. Runner loads existing registry/settings; tracks per-service due intervals via existing tier helpers; catch-all loop never exits.
5. POST metric ingest with `X-Ingest-Key` only when present. POST version-change deployment with `X-Ingest-Key`; if API contract requires operator key, follow actual endpoint dependency, not guess. Never log header/key.
6. Persistent atomic JSON VersionStore. First version establishes baseline, no deployment. Changed version posts timezone-aware deployment metadata source/previous_version then immediately re-probes.
7. HTTP call failures log redacted status/reason only.
8. Run focused tests in API container after rebuild. No live pilot URLs.
9. No commit/stage.

Do not spend more than 3 minutes on discovery. Existing partial probe and registry API are enough. If blocked, artifact immediately.

## Artifact
First line `STATUS: done` or `STATUS: blocked`; then `SKILLS LOADED`, `FILES CHANGED`, `RED EVIDENCE`, `GREEN EVIDENCE`, `NOTES`. Print `REPORT_READY: .loop/tasks/SMOKE-3A.result.md`, end turn.
