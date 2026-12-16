# SMOKE-4 fix continuation — partial code exists

Prior worker hit provider quota after landing partial fixes. Continue existing diff; do not restart or delete it. Read `.loop/tasks/SMOKE-4-FIX.dispatch.md` and current files only.

## Owned files
- `apps/api/app/services/detection.py`
- `apps/api/app/services/correlation.py`
- `apps/api/tests/test_smoke_detection.py`
- `.loop/tasks/SMOKE-4-FIX.result.md`

## Exact remaining work
1. Current `RuleEvaluation.evidence_metric_ids`, validation, lookback bound, all-check clear logic, and tests already partially exist. Preserve them.
2. Wire `evaluation.evidence_metric_ids` through `_persist_incident` into `correlation.correlate_evidence` via a minimal optional parameter (`metric_point_ids: tuple[UUID,...] = ()` or equivalent). For smoke rule, correlation must attach only those IDs; other rules unchanged. Avoid circular imports.
3. Confirm partial tests cover unknown/missing check, wrong unit, values 7/0.5, unrelated sibling evidence, silent failing check, wide stale window. Add any missing assertion only.
4. Run RED if wiring still fails, then GREEN: focused Step4, affected suites, full backend, eval. Fix only root issues from review. No git/stage/deploy/live pilots/shared-prod DB/Hermes-Office.
5. Write artifact even if provider fails; no repeated API retry loop.

Artifact first line STATUS, then files/RED/GREEN/notes. Print REPORT_READY, end.