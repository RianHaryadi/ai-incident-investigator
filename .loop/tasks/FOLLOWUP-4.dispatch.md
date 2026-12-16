TASK: Poin 4 — recursive expect_json subset

WAJIB load `test-driven-development` FIRST. Audit complete; read `.loop/tasks/FOLLOWUP-45-AUDIT.result.md`, bagian JSON. Do not repeat broad audit.

Branch `feat/smoke-monitoring`. Shared dirty tree. Preserve unrelated files. No push/deploy/external HTTP.

Owned files only:
- `apps/api/app/smoke/probe.py`
- `apps/api/tests/test_smoke_probe.py`
- `.loop/tasks/FOLLOWUP-4.result.md`

Contract:
1. Expected dict subset matches recursively at every dict depth; extra actual keys ignored.
2. Scalars compared by existing equality semantics.
3. Lists remain exact whole-list equality; no list subset semantics.
4. Useful nested failure detail includes dotted path when practical.
5. Add explicit tests through real `probe_check` + MockTransport:
   - Hermes actual `{status: ok, app: Hermes Office, timestamp: ...}` expected `{status: ok}` passes.
   - Contentflow actual `{database: ok, disk: ok, telegram: ok, memory: ok, uptimeSeconds: 123}` expected subset passes.
   - nested extra keys pass.
   - nested wrong value and missing key fail.
   - list exact behavior pinned.
6. No registry/API behavior unrelated changes.

Strict TDD: nested extra-key test RED first, then minimum recursive dict matcher. Run focused probe tests, `make test` until one full green run, `make build`. Commit only exact owned source/test paths, never `.loop/*` or unrelated files. Commit message: `feat: match nested smoke JSON subsets`. No push/deploy.

Artifact first line `STATUS: done|blocked`; sections SKILLS LOADED / FILES CHANGED / COMMIT / BEHAVIOR / RED-GREEN / GATES / ASSUMPTIONS. Exact counts. Print REPORT_READY, end turn, do not start point 5.