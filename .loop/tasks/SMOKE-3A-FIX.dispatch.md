# SMOKE-3A follow-up — exact runner fixes

No discovery. Edit only:
- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`
- `.loop/tasks/SMOKE-3A-FIX.result.md`

Fix with TDD:
1. `parse_args --state` default must honor `SMOKE_VERSION_STATE_PATH`, falling back to existing default. Compose already sets this env.
2. On version change, update VersionStore and immediate re-probe only when `post_deployment(...)` succeeds. If POST fails, keep previous version so next cycle retries deployment creation. Add regression test.
3. Keep all prior behavior. Focused tests then full combined smoke probe/runner tests. No other files, no git action, no deploy.

Artifact first line `STATUS: done|blocked`, then files/tests/evidence. Print REPORT_READY and end.
