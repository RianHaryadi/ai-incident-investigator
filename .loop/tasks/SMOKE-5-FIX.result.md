STATUS: done

SKILLS LOADED
- `test-driven-development`
- `systematic-debugging`

FILES CHANGED
- `apps/api/app/services/detection.py`
- `apps/api/app/services/correlation.py`
- `apps/api/tests/test_ticket_provider.py`
- `.loop/tasks/SMOKE-5-FIX.result.md`

RED EVIDENCE
- Regression fixture corrected to use past timestamps after first run hit unrelated resolve-time DB constraint.
- Exact reviewer scenarios then failed as expected: `2 failed`; late deployment B linked after creation, including incident created with no deployment.

GREEN EVIDENCE
- Exact regressions: `2 passed, 1 warning`.
- Focused ticket + smoke + affected detection/lifecycle/operator/investigation/production tests: `146 passed, 1 warning`.
- Full backend: `283 passed, 1 skipped, 1 warning`.
- Eval tests: `16 passed`.
- Held-out eval in scratch output directory: `18 completed, 0 failed`, evidence validity `1.0`.
- Production checker: `OK: production compose + image checks passed`.
- Production Compose config with safe placeholders: exit 0.
- `git diff --check`: exit 0.

ASSUMPTIONS
- `correlate_smoke_deployment=True` default preserves direct-call compatibility; detection passes creation state explicitly.
- Existing non-smoke rules retain prior deployment-correlation behavior.

NOTES
- Smoke deployment evidence now queried and linked only during incident creation correlation.
- Repeated smoke evaluations still add new metric/log evidence, but never deployment evidence.
- Creation with no eligible deployment remains permanently deployment-less, preserving `sha256(f"{fingerprint}:none")` through update and resolve.
- Existing Step 5 dirty implementation and unrelated dirty files preserved. No stage, commit, push, deploy, external HTTP, real secret, shared/prod DB, or Hermes-Office use.

REPORT_READY: .loop/tasks/SMOKE-5-FIX.result.md

ADDENDUM — FINAL REVIEW BLOCKER
- Added direct-call regression `test_smoke_direct_correlation_default_skips_late_deployment`.
- RED: `1 failed, 1 warning`; omitted argument linked eligible late deployment.
- Fix: `correlate_smoke_deployment` default changed from `True` to `False`.
- GREEN direct regression: `1 passed, 1 warning`.
- Focused ticket + smoke + detection tests: `68 passed, 1 warning`.
- Detection creation remains explicit: `correlate_smoke_deployment=created`.
- Non-smoke generic deployment block unchanged; `test_deployment_evidence_is_limited_to_ten_minutes_before_start` passed inside focused run.
- `git diff --check`: exit 0.
- Prior line 28 assumption superseded: direct-call compatibility now intentionally fail-closed.
- No git action, external HTTP, deploy, secrets, shared/prod DB, or Hermes-Office use.
