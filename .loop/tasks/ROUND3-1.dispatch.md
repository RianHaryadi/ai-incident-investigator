TASK: Round 3 poin 1 — pisahkan isolation probe vs handle_version

WAJIB load `test-driven-development` FIRST. Branch `feat/smoke-monitoring`. Shared dirty tree; preserve unrelated files including untracked `apps/api/uv.lock`. No push/deploy/external HTTP.

Owned files only:
- scripts/run_smoke.py
- apps/api/tests/test_smoke_runner.py
- .loop/tasks/ROUND3-1.result.md

Contract:
1. Split try boundaries in per-check loop.
2. `_probe` exception: keep current behavior for now (log type-safe, omit result, continue). Do NOT add internal_error; poin 2 awaits user approval.
3. If `_probe` succeeds but `handle_version` raises, log safe identifiers + type name only, then append ORIGINAL probe result to `results` so its failure/success metric still posts. Continue sibling checks.
4. If handle_version succeeds, append returned/rechecked result.
5. Never log exception message/URL/token/body/header/traceback.

Strict TDD: first add test where `_probe` returns known failed ProbeResult, `handle_version` raises secret-bearing exception, then assert original result is returned and its metrics posted; current code must fail because it omits. Add sibling check assertion. Preserve existing probe-exception behavior tests.

Run focused runner tests, `make test` full green, `make build`. Commit exact owned source/test files only; never `.loop/*` or unrelated files. Commit message `fix: preserve probe metrics on version errors`. Artifact first line STATUS: done|blocked; sections SKILLS LOADED / FILES CHANGED / COMMIT / BEHAVIOR / RED-GREEN / GATES / ASSUMPTIONS. Print REPORT_READY and end turn.