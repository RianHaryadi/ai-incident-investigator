STATUS: done

# GITHUB-CICD-CI-FIX — fix the real GitHub backend CI collection failure

Scope: `.github/workflows/ci.yml`, `apps/api/tests/test_ci_workflows.py`,
`.loop/tasks/GITHUB-CICD-CI-FIX.result.md`. No app source, no Compose, no
unrelated dirty files, no `.env` read, no deploy, no merge, no commit/push
(the parent handles remote actions).

## SKILLS LOADED
- `test-driven-development` (hermes)
- `github` (hermes)

## ROOT CAUSE (reproduced locally)
GitHub run 47059540262, backend job, five modules failed collection with
`ModuleNotFoundError: No module named 'scripts'`. Reproduced verbatim on the
host with the same working directory the workflow uses (`apps/api`):

```
$ cd apps/api && python -m pytest tests/ --collect-only
ERROR collecting tests/test_alert_collector.py
E   ModuleNotFoundError: No module named 'scripts'
ERROR collecting tests/test_investigation.py
ERROR collecting tests/test_scenario_bad_deploy.py
ERROR collecting tests/test_scenario_db_pool_exhaustion.py
ERROR collecting tests/test_scheduler_heartbeat.py
!!! Interrupted: 5 errors during collection !!!
```

Cause: `apps/api/pyproject.toml` sets `pythonpath = ["."]` (i.e. `apps/api`),
and the job runs pytest from `apps/api`, so `app` and `tests` resolve. The
top-level `scripts` package lives at the **repository root** (`scripts/__init__.py`,
`scripts/alert_collector.py`, `scripts/run_scenario.py`, `scripts/run_scheduler.py`,
`scripts/run_smoke.py`) and was on no import path. Five test modules import it
directly (`from scripts import alert_collector`, `from scripts import run_scenario as runner`,
`from scripts import run_scheduler`). The local Docker gate masked this because
the API dev image copies `scripts/` next to `/app`, so inside the container the
package sits in the working directory and imports fine.

`test_smoke_runner.py` was never affected: it locates the repository root
itself and inserts it into `sys.path`. The other five import `scripts` directly.

## FIX (workflow-only, smallest change)
`PYTHONPATH` on the backend job, derived from the GitHub workspace context, so
both the repository root (for `scripts`) and `apps/api` (for `app`/`tests`)
resolve, while the steps still run from `apps/api`. No change to pytest
config, no change to app packaging, no change to any step.

## EXACT DIFF
`.github/workflows/ci.yml` (backend job `env:` block):
```diff
@@ -37,6 +37,10 @@ jobs:
+      # The backend tests import the repository-root `scripts` package, but
+      # the job runs pytest from `apps/api`. Both roots go on the import path;
+      # the workspace context is used because the runner directory moves.
+      PYTHONPATH: ${{ github.workspace }}:${{ github.workspace }}/apps/api
       steps:
         - name: Checkout
           uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.2.2
```
(4 lines added, 0 removed.)

`apps/api/tests/test_ci_workflows.py` (one new test, 23 lines added, 0 removed):
```diff
@@ -145,6 +145,29 @@ def test_backend_database_url_matches_the_postgres_service() -> None:
+def test_backend_import_path_covers_the_repository_root() -> None:
+    """The backend tests import the top-level ``scripts`` package.
+
+    The job runs pytest from ``apps/api``, so the repository root must be on
+    the import path or five test modules fail to collect with
+    ``No module named 'scripts'``. The path is derived from the GitHub
+    workspace, never from a hardcoded runner directory.
+    """
+
+    backend = CI["jobs"]["backend"]
+
+    pythonpath = backend["env"]["PYTHONPATH"]
+    entries = pythonpath.split(":")
+
+    assert "${{ github.workspace }}" in entries
+    assert "${{ github.workspace }}/apps/api" in entries
+
+    # No runner-specific absolute path: the workspace moves between runners.
+    for entry in entries:
+        assert not entry.startswith("/home/runner")
+        assert not entry.startswith("/Users/")
+
+
```

Nothing else changed. `.github/workflows/publish.yml` untouched.

## RED
New assertion written first, workflow not yet fixed:
```
$ cd apps/api && DATABASE_URL=… python -m pytest tests/test_ci_workflows.py -q -p no:cacheprovider
FAILED tests/test_ci_workflows.py::test_backend_import_path_covers_the_repository_root
1 failed, 20 passed, 1 warning in 2.10s
```
Failure reason: `KeyError: 'PYTHONPATH'` — the backend job had no import path at
all, which is exactly the CI failure being fixed.

## GREEN
After adding `PYTHONPATH` to the backend job:
```
$ cd apps/api && DATABASE_URL=… python -m pytest tests/test_ci_workflows.py -q -p no:cacheprovider
21 passed, 1 warning in 1.99s
```

Functional proof that the fix resolves the actual collection failure (same
working directory the workflow uses, same two path entries, host substituted
for the workspace):
```
$ cd apps/api && PYTHONPATH=<repo>:<repo>/apps/api python -m pytest tests/ -q --collect-only
442 tests collected in 0.25s
```
Before the fix the same command aborted with 5 collection errors. No
collection error remains.

YAML parse (both workflow files, `yaml.safe_load`):
```
.github/workflows/ci.yml parsed ok, jobs: ['backend', 'frontend', 'containers']
.github/workflows/publish.yml parsed ok, jobs: ['ci-gates', 'publish']
backend env: {'DATABASE_URL': 'postgresql+psycopg://incident_ci:incident_ci_password@localhost:5432/incident_ci_db',
               'PYTHONPATH': '${{ github.workspace }}:${{ github.workspace }}/apps/api'}
```

## MUTATION CHECK (proof the new assertion bites)
Each mutation applied to the real `ci.yml`, the single relevant test run, file
restored (`RESTORED_OK True`, `UNCAUGHT: []`):

| Mutation | Result |
|---|---|
| drop the repo root from `PYTHONPATH` (keep only `…/apps/api`) | CAUGHT |
| replace both entries with a hardcoded `/home/runner/work/...` path | CAUGHT |
| drop `…/apps/api`, keep only the repo root | CAUGHT |
| remove `PYTHONPATH` entirely | CAUGHT |

## NODE 20 DEPRECATION WARNING — investigation report only
Reported, **not** acted on.

- Cause: every pinned action still runs on the Node 20 runtime. Verified by
  reading each pinned `action.yml` at its SHA:
  `actions/checkout@11d5960a` → `node20`,
  `actions/setup-python@a26af69b` → `node20`,
  `actions/setup-node@49933ea5` → `node20`,
  `docker/setup-buildx-action@8d2750c6` → `node20`,
  `docker/login-action@c94ce9fb` → `node20`,
  `docker/build-push-action@10e90e36` → `node20`.
  GitHub's warning about the deprecated Node 20 runtime therefore applies to
  all six.
- The newer majors run Node 24 (verified the same way): `actions/checkout` v5,
  `actions/setup-node` v7, `docker/setup-buildx-action` v4,
  `docker/login-action` v4, `docker/build-push-action` v7, and
  `actions/setup-python` v6.
- Why no pin change here: the task allows upgrading only when the current
  stable SHA is "already known without network". Every candidate SHA above had
  to be resolved against GitHub, so none qualified. The pins stay on the
  versions already validated by the earlier review round.
- Impact: non-blocking. The Node 20 runtime still executes; it is a
  deprecation notice, not a failure. The backend collection failure was
  unrelated to it and is fixed above.
- Recommended follow-up (parent's call, separate change): bump all six pins
  to their Node 24 majors, keeping the full-SHA pinning and the `# vX.Y.Z`
  comments, then re-run the workflow contract test — the SHA-pin assertion
  accepts the new SHAs unchanged, so only the pins themselves change.

## ASSUMPTIONS
- `${{ github.workspace }}` expands to the absolute checkout directory on
  `ubuntu-latest` (default `GITHUB_WORKSPACE`), and it is stable across the
  job's steps — true for `actions/checkout`, which runs first and does not
  move the checkout.
- `PYTHONPATH` entries are separated by `:` — correct for the Linux runner
  this job uses. A Windows runner would need `;`; the job is pinned to
  `ubuntu-latest`.
- The repository root contains no top-level module that shadows `app` or
  `tests`: `apps/api/app` and `apps/api/tests` are the only `app`/`tests`
  packages, and the root-level `config/`, `eval/`, `packages/`, `scripts/`
  directories do not collide with them. Adding the root to the import path is
  therefore safe.
- `pip install -e "apps/api[dev]"` still installs the `app` package itself;
  the added `PYTHONPATH` entry for `apps/api` is belt-and-braces for the
  `tests` package and for a checkout where the editable install resolves
  differently.
- The parent has already committed the previous CI work (`6b5e78b ci: build
  and publish images with GitHub Actions`), so both owned files are tracked and
  the diff above is against that commit. Nothing was committed here.
- The local test invocation used a scratch virtualenv and a scratch PostgreSQL
  container; the same file also runs inside the API container by the project
  gate. No `.env` was read and no secret value was inspected.

## COVERAGE LIMITS
- The workflow was not executed on GitHub; the fix was validated by parsing
  the YAML and by reproducing the collection failure with the equivalent
  `PYTHONPATH` locally.
- Only `apps/api/tests/test_ci_workflows.py` was run (21 tests). The full API
  suite was not run in this task; only `--collect-only` was used to prove the
  five modules now collect (442 tests collected, no errors).
- `actionlint` was not available; no schema validator was run.
- The Node 20 runtime survey covers the six pinned actions in `ci.yml` and
  `publish.yml` only.
