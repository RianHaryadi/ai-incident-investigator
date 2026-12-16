TASK: Round 2 poin 4 — VersionStore menolak JSON non-dict

WAJIB load `test-driven-development` FIRST. Audit complete; read `.loop/tasks/ROUND2-45-AUDIT.result.md`, bagian VERSIONSTORE. Do not repeat broad audit.

Branch `feat/smoke-monitoring`. Shared dirty tree. Preserve unrelated files. No push/deploy/external/pilot HTTP.

Owned files only:
- apps/api/app/smoke/probe.py
- apps/api/tests/test_smoke_probe.py
- apps/api/tests/test_smoke_runner.py only if runner-level baseline test needed
- .loop/tasks/ROUND2-4.result.md

Contract:
1. `VersionStore.load()` treats every valid JSON non-object as empty state: list, null, string, number, boolean. Must not call `.items()` on non-dict.
2. First observed version after such state is baseline only: rewrites valid object state, zero `/deployments`.
3. Existing missing-file, corrupt-JSON, valid-object and atomic-save behavior unchanged.
4. Minimum fix: explicit `isinstance(decoded, dict)` guard after `json.loads`.

Strict TDD:
- Parameterized RED for `[]`, `null`, JSON string, number, boolean.
- Assert `get()` returns None and `set()` rewrites object.
- Add one runner-level `handle_version` regression using non-dict state: baseline only, no deployment, if not already proven by unit test.
- RED must be actual AttributeError/current failure, not unrelated import/environment error.

Run focused probe+runner tests, `make test` full green, `make build`. Commit exact owned source/test files only; never `.loop/*` or unrelated dirty files. Commit message `fix: reject non-object smoke version state`. Artifact first line STATUS: done|blocked; sections SKILLS LOADED / FILES CHANGED / COMMIT / BEHAVIOR / RED-GREEN / GATES / ASSUMPTIONS. Print REPORT_READY and end turn.