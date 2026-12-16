# SMOKE-4 — implement smoke_check_failed detection rule

Load FIRST through Hermes Brain MCP:
- `hermes-brain_hermes_skill_get(name="test-driven-development")`
- `hermes-brain_hermes_skill_get(name="database-backed-feature-development")`
Read `.loop/tasks/SMOKE-4-AUDIT.result.md` as handoff; do not repeat broad audit.

## Owned files only
- `apps/api/app/services/detection.py`
- `apps/api/app/services/correlation.py`
- `apps/api/app/core/config.py` only if severity settings are needed
- `apps/api/tests/test_smoke_detection.py` (new)
- `apps/api/tests/test_incidents_api.py` only pinned evaluated_rules counts
- existing detection/lifecycle test files only if a genuinely stale pinned assertion needs update
- `.loop/tasks/SMOKE-4.result.md`

## Forbidden
Do not edit smoke runner/probe/registry/YAML, alerting, ticket provider, models/migrations, compose/Docker, README/docs, unrelated tests/files, `.env`, git state, deploy/push, live pilot URLs, shared/prod DB, Hermes-Office.

## Exact contract
1. Strict TDD RED→GREEN; record expected RED and focused/full GREEN.
2. Add exact constant `RULE_SMOKE_CHECK = "smoke_check_failed"` and `RULE_TITLES` entry.
3. `_evaluate_smoke_check(...) -> RuleEvaluation`, matching current evaluator pattern. Read `repository.metric_points(metric_names=("smoke_check_failed",))`.
4. Load registry once per detection run, match DB service by `(name, environment)`, tier from registry. Missing/malformed registry must not break other rules: smoke evaluation returns insufficient sample and logs warning. No guessed fallback tier.
5. N from existing `tier_failure_threshold`; lookback must support N tier intervals (`tier_interval_seconds * N`), not be limited to default 300s window. Per `(service, check)`, deterministic order; trigger when last N points are all value=1. A value=0 in the relevant tail breaks streak. No data/insufficient observations must not auto-resolve.
6. One RuleEvaluation per service. If any checks trigger, one incident through existing `incident_fingerprint(service, environment, rule)`; reason lists every failing check. Critical tier maps to existing `Severity.ERROR`; standard maps to `Severity.WARNING` (repo enum has no high/medium).
7. Add evaluator to `run_detection`; keep generic persistence/fingerprint/lifecycle. Update only pinned evaluated_rules count 4→5.
8. Correlation must have explicit smoke branch, never fall through db_pool. Attach failing smoke metric evidence for every failed check with reason naming check/failure reason. Respect evidence limit.
9. Attach only latest deployment before streak start within existing deploy-regression lookback (`detection_deploy_regression_window_seconds`), one event, relevance reason clearly equivalent to `last deployment before the failed check` plus existing non-causal disclaimer.
10. Auto-resolve: a fresh successful smoke observation after incident makes evaluation `triggered=False, sufficient_sample=True`; repeated clear detection runs use existing `consecutive_clear_count` and auto-resolve threshold. Silent/no-data runner stays insufficient and cannot clear.
11. Tests required:
   - N consecutive failures create incident;
   - one pass in middle/tail prevents incident;
   - fewer than N failures no incident;
   - two failed checks create one incident and evidence for both;
   - latest deployment attached with exact relevance intent;
   - two evaluations do not duplicate active incident/evidence;
   - pass + configured clear runs auto-resolves;
   - absent registry service insufficient/no incident;
   - standard-tier streak spanning >300s triggers;
   - severity mapping both tiers;
   - existing four-rule tests remain valid except count is 5.
12. Build API image before container tests. Run focused new tests, affected detection/correlation/lifecycle/incidents tests, then full backend. No commit/stage.

## Artifact
First line `STATUS: done` or `STATUS: blocked`, then `SKILLS LOADED`, `FILES CHANGED`, `RED EVIDENCE`, `GREEN EVIDENCE`, `NOTES`. Print `REPORT_READY: .loop/tasks/SMOKE-4.result.md`, end turn.
