TASK: Fix CI review issues, same owner

Read `.loop/tasks/GITHUB-CICD-REVIEW2.review.md`. Load `test-driven-development` and `github`. Own only `.github/workflows/ci.yml`, `.github/workflows/publish.yml`, `apps/api/tests/test_ci_workflows.py`, and `.loop/tasks/GITHUB-CICD-FIX.result.md`. Do not touch Compose or other files. No `.env`, push, commit, deploy, full suite, or Docker build.

Fix exact issues:
1. Prevent manual workflow dispatch from any non-main ref from publishing or overwriting `:main`. Add explicit `if: github.ref == 'refs/heads/main'` to publish job (main push remains normal; manual feature ref becomes safely skipped).
2. Tests assert CI includes `workflow_call` trigger.
3. Tests assert `ci-gates` reusable job has legal shape: no `runs-on`, no `steps`; exact permissions contents read and no packages write.
4. Tests tie backend `DATABASE_URL` to synthetic service username/password/database and localhost mapped port.
5. Tests assert Alembic and pytest steps individually use `working-directory: apps/api`.
6. Tests assert publish job main-ref guard.

Follow RED-GREEN for new assertions. Run only `apps/api/tests/test_ci_workflows.py` using existing verified project test invocation. Syntax parse both YAML. Artifact first line `STATUS: done|blocked`, include RED, GREEN, changed lines, coverage limits. Print REPORT_READY exact artifact path and end.