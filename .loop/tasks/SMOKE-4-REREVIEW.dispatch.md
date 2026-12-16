# SMOKE-4-REREVIEW — verify prior FAIL fixes

Independent read-only reviewer. Load `requesting-code-review`, `database-backed-feature-development`, `security-audit` if available.

Read:
- `.loop/tasks/SMOKE-4-REVIEW.review.md`
- `.loop/tasks/SMOKE-4-FIX.result.md`
- current Step 4 diff only: detection.py, correlation.py, core/config.py, test_smoke_detection.py, test_incidents_api.py.

Allowed write only `.loop/tasks/SMOKE-4-REREVIEW.review.md`. No source edits, git mutation, live pilots, deploy/push, secrets, shared/prod DB, Hermes-Office.

Verify all prior findings against current code/current disposable test DB:
1. Unknown/missing/empty check label, wrong unit, values 7/0.5 cannot trigger or become evidence. Declared check value 0/1 boolean still works.
2. Evidence for smoke incident contains exactly metric IDs in currently failing last-N tails. Sibling lone failure and old failure outside tail excluded. Two failing declared checks both included.
3. Silent formerly-failing check cannot be cleared by sibling passes after old points age out. Clear requires latest valid pass for every declared check. A real pass on every check enables existing auto-resolve.
4. Wide 5-hour window cannot trigger on 5-hour-old failures; standard 900s tier lookback still triggers across request window 300s.
5. Deployment latest-before-streak, dedupe/occurrence, severity/rule count, malformed registry behavior remain correct.
6. Check optional `evidence_metric_ids` plumbing does not alter evidence for existing four rules.
7. Run focused Step4 tests and affected tests; full backend if budget. Worker evidence full backend 255 passed/1 skipped, eval 16 passed is self-report only. Run `git diff --check`.

Fail closed. Stop at first decisive failure and write artifact. Artifact first line `VERDICT: PASS|FAIL`, then skills/files/evidence/issues/coverage limits. Print REPORT_READY, end.