TASK: Independent read-only review GitHub CI/GHCR package

Load `requesting-code-review`, `github`, and `security-audit` skills first. Repo `/home/kennyh/Documents/Kerjaan/ai-incident-investigator`, branch `feat/smoke-monitoring`.

Review current uncommitted package only:
- `.github/workflows/ci.yml`
- `.github/workflows/publish.yml`
- `infra/docker-compose.prod.yml`
- `apps/api/tests/test_ci_workflows.py`
- `apps/api/tests/test_prod_compose_images.py`
- worker result `.loop/tasks/GITHUB-CICD.result.md`

Read-only source review. Only writable path: `.loop/tasks/GITHUB-CICD.review.md`. Do not edit source, do not access `.env`, do not print credentials, do not push/commit/deploy, do not run full suite or Docker builds. May run targeted workflow/Compose contract tests and syntax/static checks already available.

Acceptance audit:
1. GitHub syntax and reusable-workflow legality, including whether called workflow permissions and triggers work.
2. Backend CI environment exactly matches Settings/Alembic/test requirements and uses a valid synthetic DB URL.
3. Both Dockerfiles target/context correct.
4. Actions pinned to real immutable commits and cache permissions sufficient under least privilege.
5. Publish cannot run from feature branch except intended manual behavior; no deploy or prod secrets.
6. Compose image-only contract and private GHCR implications.
7. Tests detect meaningful defects and do not skip silently on GitHub runner.
8. Flag any mismatch likely to fail first real GitHub run. Cite file:line.

Artifact first line `VERDICT: PASS` or `VERDICT: FAIL`, then EVIDENCE / ISSUES / COVERAGE LIMITS. Stop at first decisive FAIL, list unreviewed areas. Print `REPORT_READY: /home/kennyh/Documents/Kerjaan/ai-incident-investigator/.loop/tasks/GITHUB-CICD.review.md` and end.