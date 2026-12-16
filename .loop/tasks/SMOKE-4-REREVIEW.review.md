VERDICT: PASS

## SKILLS
- `requesting-code-review` + `references/read-only-diff-review.md`: loaded; read-only, fail-closed review applied.
- `database-backed-feature-development`: loaded; disposable DB verification applied.
- `security-audit`: loaded; findings checked against current code, added-line security scan run.

## FILES
Reviewed current Step 4 scope only:
- `apps/api/app/services/detection.py`
- `apps/api/app/services/correlation.py`
- `apps/api/app/core/config.py`
- `apps/api/tests/test_smoke_detection.py`
- `apps/api/tests/test_incidents_api.py`

Contract/context read: prior FAIL artifact, fix self-report, smoke registry, detection repository, test DB fixtures, Docker/pytest config. No source, git state, pilot, deployment, shared/prod DB, or unrelated file changed. Only this review artifact written.

## EVIDENCE
### Gates independently run
- API image build: PASS.
- Focused Step 4: `27 passed, 1 warning in 13.16s`.
- Affected suites (`test_detection.py`, `test_incidents_api.py`, `test_lifecycle.py`, `test_new_rules.py`, `test_smoke_registry.py`, `test_smoke_detection.py`, `test_scenario_db_pool_exhaustion.py`, `test_constraints.py`): `85 passed, 1 warning in 49.88s`.
- Full backend: `255 passed, 1 skipped, 1 warning in 98.09s`.
- Eval contracts: `16 passed in 0.13s`.
- `git diff --check -- <five scoped paths>`: clean, exit 0.
- Added-line security scan for hardcoded secrets, shell execution, `eval`/`exec`, pickle, and formatted SQL: clean.
- Direct trust-boundary probe: 8 assertions passed; empty/missing/undeclared check, wrong unit, `7`, and `0.5` rejected; declared boolean `0` and `1` accepted.
- Tests use disposable compose DB: `tests/conftest.py:63-88,116-119` drops/recreates schema at session start and truncates domain tables per test.

### Prior FAIL fixes
1. Trust boundary: PASS. `detection.py:547-565` requires `unit == "boolean"`, value in `(0, 1)`, non-empty string label, and declared check membership. Regression cases pass at `test_smoke_detection.py:461-519`; direct 8-case probe confirms both rejection and valid 0/1 behavior.
2. Exact smoke evidence: PASS. `detection.py:662-667,709-727` derives IDs only from each currently failing last-N tail. `detection.py:836-846` passes them through. `correlation.py:286-290` filters smoke candidates by those exact IDs. Tests confirm two failing declared checks both attach two points (`test_smoke_detection.py:226-249`), undeclared points attach none (`:522-544`), and sibling lone failure attaches none (`:547-574`). Older points outside each tail are absent because only `tail` IDs enter `evidence_metric_ids`.
3. Safe clear semantics: PASS. `detection.py:671-707` returns a clear verdict only when every declared check has a latest valid pass. Silent former failure remains insufficient sample/open (`test_smoke_detection.py:579-615`); real passes for all declared checks auto-resolve (`:618-659`).
4. Fresh lookback: PASS. `detection.py:625-635` bounds observations to `end - interval*threshold`. Five-hour-old failures do not trigger (`test_smoke_detection.py:664-689`); standard-tier 900-second lookback still permits a streak spanning a 300-second request window (`:388-410`).
5. Preserved behavior: PASS. Latest pre-streak deployment test passes (`test_smoke_detection.py:268-306`); repeated detection dedupes incident/evidence (`:309-322`); severity mapping passes (`:413-433`); malformed registry leaves other rules running (`:369-385`); rule count remains exactly 5 (`test_incidents_api.py:211,231`). Full backend covers existing dedupe/occurrence behavior.
6. Existing four rules: PASS. `RuleEvaluation.evidence_metric_ids` defaults empty (`detection.py:83-89`); caller always passes it (`:836-846`); filtering is guarded by `rule_id == RULE_SMOKE_CHECK` (`correlation.py:286-290`). Affected and full backend suites are green, so prior four-rule evidence behavior remains intact.

## ISSUES
- Blocking issues: none.
- INFO: Starlette/FastAPI `httpx` deprecation warning remains; unrelated to SMOKE-4.

## COVERAGE LIMITS
- No live pilot HTTP, outbound alert, deploy/push, shared/prod DB, concurrency probe, or production runtime verification; prohibited by dispatch.
- Review validates current worktree and disposable compose DB only.
- Worker self-report was not trusted as evidence; full backend and eval counts were independently reproduced.

REPORT_READY