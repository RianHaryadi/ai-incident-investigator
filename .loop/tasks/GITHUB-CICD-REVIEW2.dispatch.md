TASK: Fast independent CI review, 5-minute hard budget

Load `requesting-code-review` first. Read only these files: `.github/workflows/ci.yml`, `.github/workflows/publish.yml`, `infra/docker-compose.prod.yml`, `apps/api/tests/test_ci_workflows.py`, `apps/api/tests/test_prod_compose_images.py`. Do not run tests, shells, network, GitHub API, Docker, or broad searches. Do not inspect `.env`. Do not edit source. Only writable path: `.loop/tasks/GITHUB-CICD-REVIEW2.review.md`.

Static acceptance check only:
- workflow reusable-call syntax and permissions legal;
- DB URL valid and aligned with synthetic Postgres service;
- action contexts/targets/tags plausible;
- no deploy/secrets;
- Compose image variables cover migrate/api/smoke/scheduler/web;
- tests meaningfully enforce contract.

Stop at first decisive defect. Artifact first line `VERDICT: PASS` or `VERDICT: FAIL`; then EVIDENCE, ISSUES with file:line, COVERAGE LIMITS. Write artifact immediately within 5 minutes, print REPORT_READY exact path, end turn.