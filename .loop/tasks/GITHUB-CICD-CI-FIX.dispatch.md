TASK: Fix real GitHub backend CI collection failure

Load `test-driven-development` and `github`. Own only `.github/workflows/ci.yml`, `apps/api/tests/test_ci_workflows.py`, `.loop/tasks/GITHUB-CICD-CI-FIX.result.md`. Do not touch app source, Compose, unrelated dirty files, `.env`; no deploy/merge. Parent will commit/push.

Evidence: GitHub run 47059540262 backend executes from `apps/api`; five modules fail collection with `ModuleNotFoundError: No module named 'scripts'` (`test_alert_collector.py`, `test_investigation.py`, scenario tests, scheduler heartbeat). Repo root package `scripts/` must be on Python path. Local Docker gate masks this because image layout differs.

Implement smallest workflow-only fix. Preferred: set backend job `PYTHONPATH` so both `apps/api` package and repo root imports resolve while steps still run from `apps/api`. Use GitHub workspace context, not hardcoded runner path. Add strict test proving backend env includes repo root in import path and mutation-check it. Avoid changing pytest config or app packaging.

Also investigate Node 20 deprecation warning only enough to report; do not upgrade action pins in this task unless current stable SHA is already known without network. Warning is non-blocking.

TDD: new assertion RED on current workflow, workflow fix, targeted `test_ci_workflows.py` GREEN. Parse YAML. Artifact first line STATUS: done|blocked, include exact diff, RED/GREEN, assumptions. Print REPORT_READY exact path and end.