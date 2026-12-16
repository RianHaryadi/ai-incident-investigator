STATUS: done

# GITHUB-CICD-FIX — fixes for GITHUB-CICD-REVIEW2 findings

Scope: `.github/workflows/ci.yml`, `.github/workflows/publish.yml`,
`apps/api/tests/test_ci_workflows.py`, `.loop/tasks/GITHUB-CICD-FIX.result.md`.
Compose and every other file untouched. No `.env` read, no push, no commit,
no deploy, no full suite, no Docker build.

## SKILLS LOADED
- `test-driven-development` (hermes)
- `github` (hermes)

## REVIEW ISSUES ADDRESSED
| # | Review issue | Fix |
|---|---|---|
| 1 | MEDIUM — `workflow_dispatch` from any ref could overwrite the moving `:main` tag | `publish.yml`: `publish` job now carries `if: github.ref == 'refs/heads/main'`. A push to `main` keeps `github.ref == refs/heads/main` and publishes normally; a manual dispatch from a feature ref evaluates false and the job is skipped — no image is pushed, `:main` is untouched |
| 2 | MEDIUM — no assertion that `ci.yml` declares `workflow_call` | new test `test_ci_declares_the_workflow_call_trigger` |
| 3 | MEDIUM — reusable-call shape unchecked (`runs-on`/`steps` illegal on a `uses` job; `packages: write` unchecked) | new test `test_ci_gates_reusable_job_has_a_legal_shape`: asserts `ci-gates` has no `runs-on`, no `steps`, `permissions == {"contents": "read"}` exactly, and no `packages` key |
| 4 | MEDIUM — `DATABASE_URL` not tied to the Postgres service credentials/port | new test `test_backend_database_url_matches_the_postgres_service`: rebuilds the expected URL from the service's own `POSTGRES_USER`/`POSTGRES_PASSWORD`/`POSTGRES_DB` and the mapped host port, so any typo in either place fails the assertion |
| 5 | LOW — `working-directory` only checked as a set member | new test `test_alembic_and_pytest_steps_each_run_from_the_api_directory`: locates the `alembic upgrade head` step and the `pytest` step individually and asserts each has `working-directory == "apps/api"`. The old set-based assertion was removed |
| 6 | LOW — publish job main-ref guard unasserted | covered by the new test `test_publish_job_only_runs_on_the_main_ref` (asserts `publish["if"] == "github.ref == 'refs/heads/main'"`) |

Review issue 6 in the review file (`docker-compose.prod.yml` header does not state that `DATABASE_URL` must point at the compose host `db:5432`) is **not** fixed: Compose is explicitly outside this task's ownership.

## FILES CHANGED
- `.github/workflows/publish.yml` — 4 lines added (comment + `if:` guard on the `publish` job). No other change.
- `apps/api/tests/test_ci_workflows.py` — 5 new tests added, 1 old assertion block replaced by a stricter per-step test. No workflow implementation other than the guard above.
- `.github/workflows/ci.yml` — **not modified**. Issues 2, 4 and 5 were test-coverage gaps; the workflow already satisfied them. The file is byte-identical to the previous delivery.
- `.loop/tasks/GITHUB-CICD-FIX.result.md` — this artifact.

## CHANGED LINES
`publish.yml` (publish job):
```yaml
  publish:
    name: Publish images
    needs:
      - ci-gates
+    # A manual dispatch can select any ref. Only the main branch may publish
+    # the moving `:main` tag; a dispatch from a feature ref is skipped.
+    if: github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
```

`test_ci_workflows.py` — added after `test_ci_runs_on_pull_requests_and_on_feature_and_main_pushes`:
```python
def test_ci_declares_the_workflow_call_trigger() -> None:
    """The publish workflow calls this one; without the trigger it cannot run."""

    assert "workflow_call" in _triggers(CI)
```

replaced the set-based working-directory block in
`test_ci_backend_job_installs_the_api_dev_dependencies_and_runs_the_tests` with:
```python
def test_alembic_and_pytest_steps_each_run_from_the_api_directory() -> None:
    """A misplaced step fails at runtime, not as an assertion error."""

    backend = CI["jobs"]["backend"]

    alembic_step = next(
        step for step in _steps(backend) if "alembic upgrade head" in step.get("run", "")
    )
    pytest_step = next(
        step for step in _steps(backend) if "pytest" in step.get("run", "")
    )

    assert alembic_step["working-directory"] == "apps/api"
    assert pytest_step["working-directory"] == "apps/api"


def test_backend_database_url_matches_the_postgres_service() -> None:
    """A typo in the URL is a connection error, not a test failure."""

    backend = CI["jobs"]["backend"]
    postgres = backend["services"]["postgres"]
    service_env = postgres["env"]
    url = backend["env"]["DATABASE_URL"]

    assert url == (
        f"postgresql+psycopg://"
        f"{service_env['POSTGRES_USER']}:{service_env['POSTGRES_PASSWORD']}"
        f"@localhost:{postgres['ports'][0].split(':')[0]}/"
        f"{service_env['POSTGRES_DB']}"
    )
```

added after `test_publish_waits_for_the_ci_gates_before_publishing`:
```python
def test_ci_gates_reusable_job_has_a_legal_shape() -> None:
    """``jobs.<id>.uses`` may not carry ``runs-on`` or ``steps``."""

    ci_gates = PUBLISH["jobs"]["ci-gates"]

    assert "runs-on" not in ci_gates
    assert "steps" not in ci_gates
    assert ci_gates["permissions"] == {"contents": "read"}
    assert "packages" not in ci_gates["permissions"]


def test_publish_job_only_runs_on_the_main_ref() -> None:
    """A manual dispatch from a feature ref must not overwrite ``:main``."""

    publish = PUBLISH["jobs"]["publish"]

    assert publish["if"] == "github.ref == 'refs/heads/main'"
```

## RED
Command (host venv, project invocation for this file):
`cd apps/api && DATABASE_URL=… /tmp/redvenv/bin/python -m pytest tests/test_ci_workflows.py -q -p no:cacheprovider`

With the new assertions written and **before** the `publish.yml` guard was added:
```
FAILED tests/test_ci_workflows.py::test_publish_job_only_runs_on_the_main_ref
1 failed, 19 passed, 1 warning in 1.91s
```
The failure was the intended one: `publish` had no `if` key (`KeyError`), i.e. the manual-dispatch-from-a-feature-ref hole was real.

The other four new assertions were GREEN on first run because `ci.yml` and the existing `ci-gates` job already satisfied them — they close review coverage gaps rather than broken behaviour. To prove they are not vacuous, each was mutation-checked (see below).

## GREEN
Same command, after adding the `if:` guard:
```
20 passed, 1 warning in 1.81s
```
Re-run at the end of the task: `20 passed, 1 warning in 1.90s`.

YAML syntax parse (both files, `yaml.safe_load`):
```
.github/workflows/ci.yml parsed ok, jobs: ['backend', 'frontend', 'containers']
.github/workflows/publish.yml parsed ok, jobs: ['ci-gates', 'publish']
```

## MUTATION CHECK (proof the new assertions bite)
Each mutation was applied to the real file, the single relevant test was run, and the file was restored (`RESTORED_OK True True`; `UNCAUGHT: []`):

| Mutation | Test | Result |
|---|---|---|
| remove `workflow_call:` from `ci.yml` | `test_ci_declares_the_workflow_call_trigger` | CAUGHT |
| add `runs-on` to the `ci-gates` reusable job | `test_ci_gates_reusable_job_has_a_legal_shape` | CAUGHT |
| add `packages: write` to `ci-gates.permissions` | `test_ci_gates_reusable_job_has_a_legal_shape` | CAUGHT |
| typo `incident_ci_password` → `typo_password` in `DATABASE_URL` | `test_backend_database_url_matches_the_postgres_service` | CAUGHT |
| drop `working-directory: apps/api` from the Alembic step | `test_alembic_and_pytest_steps_each_run_from_the_api_directory` | CAUGHT |
| remove the `if:` guard from the `publish` job | `test_publish_job_only_runs_on_the_main_ref` | CAUGHT |

## COVERAGE LIMITS
- Static only. No workflow was executed on GitHub; `actionlint` was not run; no schema validator was available. The `if:` expression was checked by parsing, not by a GitHub runtime.
- The `if:` guard covers the `publish` job only. The `ci-gates` job still runs on a manual dispatch from a feature ref — it only runs tests and pushes nothing, so the `:main` overwrite hole is closed, but a feature-ref dispatch still consumes CI minutes. Guarding `ci-gates` too was not requested and was not added.
- `github.ref` is the ref of the triggering event; on `push` to `main` it is `refs/heads/main`, on `workflow_dispatch` it is the selected branch. A dispatch against a tag or a SHA gives a ref that is not `refs/heads/main` and is therefore skipped — intended.
- Only `apps/api/tests/test_ci_workflows.py` was run. The full suite, `make build`, and Docker builds were out of scope by instruction and were **not** executed.
- `apps/api/tests/test_prod_compose_images.py` was not run in this task (not an owned file for this fix round); it was unaffected — nothing it asserts changed.
- The host venv used for the run lives outside the repository; the same file is exercised inside the API container by the project gate.
- Review issue 6 (Compose header should state `DATABASE_URL` must target `db:5432`) remains open by ownership.
