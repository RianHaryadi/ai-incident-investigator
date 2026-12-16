STATUS: done

SKILLS LOADED
- `test-driven-development` loaded by assigned Herdr worker.

FILES CHANGED
- `scripts/run_scenario.py`
- `apps/api/tests/test_scenario_bad_deploy.py`

RED
- Reviewer repro accepted valid create/resolve body despite `X-Skipped-Events: 1`.
- New tests cover nonzero, negative, hexadecimal, non-ASCII/non-decimal, absent, and zero header cases.

GREEN
- Runner now calls `_check_skipped_events(response)` before parsing/trusting collector event body.
- Missing header remains compatible as zero.
- Header must match base-10 digits; malformed values fail with `ScenarioError`.
- Nonzero count fails with `ScenarioError` stating event history is incomplete.
- Combined current-image gate run by lead:
  `tests/test_scenario_bad_deploy.py tests/test_alert_collector.py tests/test_make_scenario_targets.py tests/test_compose_scenario_api.py tests/test_scenario_db_pool_exhaustion.py`
  Result: `67 passed, 2 skipped, 1 warning in 32.38s`.
- `git diff --check`: PASS.

NOTES
- Assigned pane hit provider quota after source/tests landed, before artifact write. Lead verified current source and tests, then wrote this artifact from real output.
- No git action, external HTTP, deploy, secret access, shared/prod DB, or Hermes-Office.

REPORT_READY: .loop/tasks/SMOKE-6D-RUNNER-FIX.result.md