# SMOKE-4-FIX — close review defects exactly

Read `.loop/tasks/SMOKE-4-REVIEW.review.md` once. Load `test-driven-development` first if context lost. Do not repeat audit.

## Owned files only
- `apps/api/app/services/detection.py`
- `apps/api/app/services/correlation.py`
- `apps/api/tests/test_smoke_detection.py`
- `.loop/tasks/SMOKE-4-FIX.result.md`

## Exact fixes, TDD
1. Trust boundary: only points whose `labels["check"]` exactly matches a check name declared in matched registry service may participate. Missing/empty/unknown label ignored. Require `unit == "boolean"` and `value` exactly `0` or `1`; wrong unit/non-boolean ignored. If no valid observations, insufficient sample. Add tests through ordinary ingest/service rows or direct points for unknown, missing, wrong unit, value 7, value 0.5.
2. Exact evidence: extend `RuleEvaluation` minimally with immutable smoke evidence identity (prefer `evidence_metric_ids: tuple[UUID, ...] = ()`). On triggered smoke evaluation, include only IDs in each currently failing check's last-N tail. `_persist_incident` passes this to `correlation.correlate_evidence`; correlation smoke branch filters strictly to those IDs. Existing rules pass empty/default and remain unchanged. Incident reason lists only declared currently-failing checks. Add test where sibling has lone failure inside window; it must not become evidence. Unknown check never reason/evidence.
3. Safe clear semantics under one service fingerprint: when no check currently has failing tail, return `sufficient_sample=True` only if EVERY check declared for the service has at least one valid observation in lookback and its latest valid observation is `value=0`. A silent/missing declared check or latest value=1 with fewer than N returns insufficient and cannot increment clear count. This makes sibling passes unable to clear a silent failed check after old failures age out. Add incident lifecycle regression reproducing reviewer Q.
4. Lookback freshness: query lower bound must be exactly `end - tier_interval_seconds * threshold` (bounded current tier span), not `min(start, ...)`. This still allows standard 900s rule across a 300s request window, but a 5-hour-wide request cannot trigger on 5-hour-old failures. Add regression.
5. Preserve: `[1,0,1]` no trigger, `[0,1,1]` trigger at N=2, standard >300s trigger, one incident/fingerprint, deployment latest-before-streak, severity, other rules.
6. Keep API/model/migration unchanged. No new abstraction beyond minimal RuleEvaluation evidence IDs/filter param.
7. Build image, focused Step4 tests, affected suites, full backend, eval. No git/stage/deploy/live pilots/shared-prod DB/Hermes-Office.

## Artifact
First line `STATUS: done|blocked`, then files, RED, GREEN, notes. Print REPORT_READY, end.