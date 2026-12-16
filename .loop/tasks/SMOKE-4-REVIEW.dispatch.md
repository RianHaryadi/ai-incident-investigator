# SMOKE-4-REVIEW — independent detection rule acceptance

Load FIRST through Hermes Brain MCP:
- `hermes-brain_hermes_skill_get(name="requesting-code-review")`
- `hermes-brain_hermes_skill_get(name="database-backed-feature-development")`
- `hermes-brain_hermes_skill_get(name="security-audit")`

Review current uncommitted Step 4 only:
- `apps/api/app/services/detection.py`
- `apps/api/app/services/correlation.py`
- `apps/api/app/core/config.py`
- `apps/api/tests/test_smoke_detection.py`
- `apps/api/tests/test_incidents_api.py`
Read `.loop/tasks/SMOKE-4.dispatch.md` and audit handoff. Worker result is self-report.

Allowed write only `.loop/tasks/SMOKE-4-REVIEW.review.md`. No source edits, git mutation, live HTTP, deploy/push, secrets, shared/prod DB, Hermes-Office.

Adversarial checks:
1. Exact constant/title; registry loaded once; malformed/missing registry doesn't break other rules.
2. Tier/service/check trust boundary: evaluator must not trigger on an unknown check label absent from registry, malformed/missing check label, wrong unit, or non-boolean value. Decide from contract and flag any unvalidated telemetry that can fabricate incident.
3. Streak order and pass semantics: explicitly exercise `[1,0,1]` at threshold 2 (pass in middle), `[1,1,0]`, fewer than N, and standard points spanning >300s. Ensure query/lookback/window semantics don't use arbitrarily stale points unexpectedly.
4. Multiple checks: one incident/fingerprint; reason names only currently failing checks; evidence includes required failing tails for each. Check whether correlation attaches unrelated old failure points or unknown checks and whether that contradicts required evidence.
5. Deployment: latest before streak start, exact deploy-regression lookback, no post-failure deployment, one event, clear non-causal reason.
6. Duplicate detection: no incident/evidence duplication, occurrence count only moves for new points.
7. Auto-resolve: pass creates sufficient clear evaluation; no data/partial observations do not clear. Examine multi-check partial-data case against one-incident contract and user acceptance.
8. Severity legal enum + configurable settings; pinned rule count exactly 5.
9. Existing four rules/correlation unchanged. Detection remains DB-only.
10. Tests must be mutation-sensitive, not fixture-friendly. Run focused tests and affected/full backend if budget. `git diff --check`.

Stop at first decisive FAIL; write artifact immediately and list unreviewed areas. Do not fix.

Artifact first line `VERDICT: PASS|FAIL`, then skills/files/evidence/issues/coverage limits. Print REPORT_READY, end.