TASK: Final verification only for GitHub CI/GHCR package

Load `github` skill first. Read `.loop/tasks/GITHUB-CICD.result.md`, `.loop/tasks/GITHUB-CICD-REVIEW2.review.md`, `.loop/tasks/GITHUB-CICD-FIX.result.md`. Do not edit source. Only writable path: `.loop/tasks/GITHUB-CICD-VERIFY.result.md` and repo-local scratch logs under `.loop/scratch/`. Do not access `.env` or print credentials. No push, commit, deploy, package install, or network.

Run current-tree gates serially:
1. `git diff --check`.
2. Targeted contract tests for `apps/api/tests/test_ci_workflows.py` and `apps/api/tests/test_prod_compose_images.py` using existing project test mechanism.
3. Parse both workflows with installed YAML parser.
4. Render production Compose with explicit safe placeholder env vars. Never source `.env`.
5. `make test` full gate. If one alert-collector/network test flakes, record exact failure then rerun that exact test once and rerun full `make test` once; no code changes.
6. `make build` full gate.

Artifact first line STATUS: done only if all required gates ultimately pass; otherwise STATUS: blocked. Include exact commands, pass counts, failure/retry evidence, no source modifications, coverage limits. Write artifact, print REPORT_READY exact path, end.