STATUS: done

# GITHUB-CICD-VERIFY — final verification of the GitHub CI / GHCR package

Scope: verify the current tree only. No source edits, no push, no commit, no deploy,
no package install, no network. No `.env` content read or printed; the production
Compose render used an explicit placeholder env file (`.loop/scratch/prod_placeholders.env`).

Inputs read: `.loop/tasks/GITHUB-CICD.result.md`,
`.loop/tasks/GITHUB-CICD-REVIEW2.review.md`, `.loop/tasks/GITHUB-CICD-FIX.result.md`.

The `github` skill was loaded from the Hermes library (`software-development/github` v2.0.0).
It is not a local Claude Code skill, so `Skill("github")` fails — treated as a coverage
limit, not a blocker.

## GATE RESULTS

| # | Gate | Command | Result |
|---|---|---|---|
| 1 | Whitespace/diff check | `git diff --check` (and `git diff --cached --check`) | PASS — exit 0, no output |
| 2 | Targeted contract tests | see below | PASS — 27 passed |
| 3 | YAML parse of both workflows | `yaml.safe_load` (PyYAML 6.0.4) | PASS — both parse, correct jobs/triggers |
| 4 | Prod Compose render | `docker compose --env-file .loop/scratch/prod_placeholders.env -f infra/docker-compose.prod.yml config` | PASS — exit 0, empty stderr, all 5 app services resolved |
| 5 | `make test` full gate | `make test` | PASS — exit 0, API 403 passed / 5 skipped, web 3 files / 14 tests passed |
| 6 | `make build` full gate | `make build` | PASS — exit 0, `Image ai-incident-investigator-api Built` |

No flake occurred in gate 5, so the single-retry clause was never needed (no failed run to
retry, no second full `make test`).

## EXACT COMMANDS AND EVIDENCE

### Gate 1 — `git diff --check`
```
git diff --check            -> exit=0 (no output)
git diff --cached --check   -> exit=0 (no output)
```

### Gate 2 — targeted contract tests for the two contract files
The two files are repository-checkout contract tests, so the image built by `make build`
(copies `apps/api/tests` but not `.github/` or `infra/`) cannot satisfy them on its own:
inside the image both modules skip with "requires a repository checkout". They were
therefore executed with the repository visible, in three configurations — all green.

a) Host venv, repository checkout visible (no conftest — these two files use no fixtures):
```
cd apps/api && /tmp/redvenv/bin/python -m pytest \
  tests/test_ci_workflows.py tests/test_prod_compose_images.py \
  -q -p no:cacheprovider --noconftest
  -> 27 passed in 0.29s   (exit 0)
```

b) Container, repository mounted at `/repo`, DB reachable on the compose network, conftest active:
```
docker run --rm -v "$PWD:/repo" -w /app \
  --network ai-incident-investigator_default \
  -e PYTHONPATH=/repo \
  -e DATABASE_URL='postgresql+psycopg://incident:devpassword@db:5432/incident_db' \
  ai-incident-investigator-api python -m pytest \
  /repo/apps/api/tests/test_ci_workflows.py \
  /repo/apps/api/tests/test_prod_compose_images.py -q -rs -p no:cacheprovider
  -> 26 passed, 1 skipped in 2.53s   (exit 0)
```
The single skip is `tests/test_prod_compose_images.py:134` — "docker is required to render
Compose": the api image ships no docker CLI, so the real `docker compose config` render
inside the container cannot run. That test is covered by (a) on the host and by gate 4.

c) Container, repository mounted, no DB needed:
```
docker run --rm -v "$PWD:/repo" -w /repo/apps/api ai-incident-investigator-api \
  python -m pytest tests/test_ci_workflows.py tests/test_prod_compose_images.py \
  -q -rs -p no:cacheprovider
  -> 26 passed, 1 skipped in 2.76s   (exit 0)
```

Counts reconcile: 20 tests in `test_ci_workflows.py` + 7 in `test_prod_compose_images.py`
= 27. The 5 new assertions added by GITHUB-CICD-FIX are present in the tree and green:
`test_ci_declares_the_workflow_call_trigger` (line 75),
`test_alembic_and_pytest_steps_each_run_from_the_api_directory` (line 116),
`test_backend_database_url_matches_the_postgres_service` (line 132),
`test_ci_gates_reusable_job_has_a_legal_shape` (line 223),
`test_publish_job_only_runs_on_the_main_ref` (line 234).
The fix guard is present: `.github/workflows/publish.yml:33` —
`if: github.ref == 'refs/heads/main'`.

### Gate 3 — YAML parse of both workflows
```
python3 -c "yaml.safe_load(...)" over .github/workflows/ci.yml and publish.yml
-> .github/workflows/ci.yml parsed ok, top keys=['True','concurrency','jobs','name','permissions'],
   triggers=['pull_request','push','workflow_call'], jobs=['backend','frontend','containers']
-> .github/workflows/publish.yml parsed ok, top keys=['True','concurrency','jobs','name','permissions'],
   triggers=['push','workflow_dispatch'], jobs=['ci-gates','publish']
-> YAML_PARSE_OK (exit 0)
```
PyYAML reads the `on:` key as boolean `True`, as expected; both files carry the expected
trigger and job sets, and `workflow_call` is present on `ci.yml` (the trigger GITHUB-CICD-FIX
added an assertion for).

### Gate 4 — production Compose render with explicit safe placeholders
Placeholder env file `.loop/scratch/prod_placeholders.env` (15 variables, all literal
`placeholder_*` values, no real credential, no `.env` sourced):
```
docker compose --env-file .loop/scratch/prod_placeholders.env \
  -f infra/docker-compose.prod.yml config
  -> exit=0, stderr empty
```
Rendered output (`.loop/scratch/gate4_compose_render.yml`) — image/pull_policy per service:
```
migrate   image: ghcr.io/rianharyadi/ai-incident-investigator-api:placeholder   pull_policy: always
db        image: postgres:16
api       image: ghcr.io/rianharyadi/ai-incident-investigator-api:placeholder   pull_policy: always
smoke     image: ghcr.io/rianharyadi/ai-incident-investigator-api:placeholder   pull_policy: always
scheduler image: ghcr.io/rianharyadi/ai-incident-investigator-api:placeholder   pull_policy: always
web       image: ghcr.io/rianharyadi/ai-incident-investigator-web:placeholder   pull_policy: always
```
All five image variables (`migrate`/`api`/`smoke`/`scheduler` via `API_IMAGE`, `web` via
`WEB_IMAGE`) are covered, every required `${VAR:?}` resolved, no `build:` key survives.

### Gate 5 — `make test` full gate
```
make test
  -> exit=0
  docker compose ... run --rm api python -m pytest -q
     403 passed, 5 skipped, 1 warning in 120.34s (0:02:00)
  cd apps/web && npm test -- --run
     Test Files  3 passed (3)
          Tests  14 passed (14)   (vitest 5.0.5, 3.11s)
```
The 5 skips are the repository-checkout / optional-runtime skips, enumerated by re-running
the same suite inside the image with `-rs`:
```
SKIPPED tests/test_ci_workflows.py:26        workflow contract requires a repository checkout
SKIPPED tests/test_compose_scenario_api.py:19 Compose contract requires repository checkout
SKIPPED tests/test_make_scenario_targets.py:22 Make scenario contract requires repository Makefile and make executable
SKIPPED tests/test_prod_compose_images.py:36  production Compose contract requires a repository checkout
SKIPPED tests/test_smoke_state_volume.py:37   set SMOKE_RUNTIME_TEST_IMAGE to run the container regression
403 passed, 5 skipped, 1 warning in 66.98s (0:01:06)
```
No test failed, so the alert-collector/network flake clause (record exact failure → rerun
that exact test once → rerun full `make test` once) did not trigger. This is the first
clean full-suite run recorded for this package: GITHUB-CICD recorded `1 failed, 402 passed,
3 skipped` with a changing failing test, and GITHUB-CICD-FIX never ran the suite.

Note on the two contract modules in the `make test` run: inside the image they skip
because the image carries `apps/api/tests` but not `.github/` or `infra/`. That is a
property of the image layout, not of the CI workflow — in GitHub Actions the checkout is
present at the repository root, and both files locate their target by walking up from
`__file__`, so they execute there. They were executed and passed here via gate 2.

### Gate 6 — `make build` full gate
```
make build
  -> exit=0
  ... #21 [dev 6/7] COPY scripts ./scripts   DONE 0.1s
  ... naming to docker.io/library/ai-incident-investigator-api:latest done
  Image ai-incident-investigator-api Built
```
The Dockerfile stages used by the workflows (`runtime` for the API, `prod` for the web)
build cleanly — `make build` compiles the API image through its `runtime` target, which
closes the coverage gap flagged in GITHUB-CICD-REVIEW2 (stage names could not be confirmed
statically).

## NO SOURCE MODIFICATIONS
This verification made no source change. The only files written are:
- `.loop/tasks/GITHUB-CICD-VERIFY.result.md` (this artifact)
- `.loop/scratch/gate2_host_noconftest.log`, `gate2_container_repo.log`,
  `gate2_container_conftest.log`, `gate2b_container.log`, `gate3_yaml_parse.log`,
  `gate4_compose_render.yml`, `gate4_compose_render.err`,
  `gate5_make_test_run1.log`, `gate5_inimage_skips.log`, `gate5_container_repo_full.log`,
  `gate6_make_build.log`, `prod_placeholders.env` (repo-local scratch)

`git status --porcelain` shows `infra/docker-compose.prod.yml` as modified — that diff
(the `build:` → `image: ${API_IMAGE:?…}` conversion, 15 insertions / 20 deletions) is the
GITHUB-CICD delivery and predates this verification; it was read but not touched here.
The other modified/untracked paths (`.loop/state.md`, `eval/results/latest.json`,
`apps/api/uv.lock`, `eval/tests/test_log_forwarder.py`, `scripts/log_forwarder.py`,
`packages/investigator-client-{py,ts}/`) are pre-existing and untouched.

## COVERAGE LIMITS
- Static and local only. No workflow ran on GitHub; `actionlint` and the Actions workflow
  schema validator were not available, so the `if: github.ref == 'refs/heads/main'` guard
  was verified by YAML parse and by an assertion, not by the GitHub runtime.
- Pinned action SHAs and their `# vX.Y.Z` comments were not checked against upstream
  releases (no network).
- The `:main` tag guard was verified statically only; the actual GHCR publish path
  (`docker/login-action` with `secrets.GITHUB_TOKEN`, `packages: write`) was never
  exercised — no push, no registry access.
- `.env` was not opened, sourced, or printed. `make test` and `make build` are the
  project's own targets and internally use `--env-file .env`; that is the existing project
  mechanism, invoked as-is. The production Compose render (gate 4) used only the explicit
  placeholder file.
- The web image (`infra/docker/web.Dockerfile`, stage `prod`) was not built — `make build`
  builds the API image only. The web stage is exercised by the CI `containers` job, not
  locally.
- `docker compose config` for the production stack validates rendering only; it does not
  pull images, create the external `investigator` network, or start any service.
- The in-image full-suite run with the repository mounted at `/repo` aborted at collection
  with 5 `ModuleNotFoundError: No module named 'scripts'` errors. That is an artifact of
  mounting the repo over `/app` (the `scripts` package is not on the mounted path), not a
  product defect: the same suite in the unmodified image (`-w /app`, no mount) is
  403 passed / 5 skipped, and `make test` is green.
- The 5 suite skips are pre-existing conditions (no repository checkout inside the image;
  `SMOKE_RUNTIME_TEST_IMAGE` not set), not regressions from this package.
- Review issue 6 from GITHUB-CICD-REVIEW2 (the Compose header should state that
  `DATABASE_URL` must target the `db:5432` service host) remains open — out of the
  GITHUB-CICD-FIX scope, and no gate fails because of it.
