STATUS: done

# GITHUB-CICD-CI-FIX2 — fix the second round of real GitHub backend CI failures

Scope: `.github/workflows/ci.yml`, `apps/api/tests/test_ci_workflows.py`,
`apps/api/tests/test_smoke_registry.py`,
`.loop/tasks/GITHUB-CICD-CI-FIX2.result.md`. No app source, no Compose edit,
no `.env` read, no deploy/merge/commit/push. The parent handles remote actions.

## SKILLS LOADED
- `test-driven-development` (hermes)
- `systematic-debugging` (hermes)
- `github` (hermes)

## EVIDENCE BASIS
Run 47060500730 (after the import-path fix): 437 passed, 3 failed, 2 skipped.
Two of the three failures are addressed here; the third (`2 skipped`) is
unchanged and is not in scope.

Both failures were reproduced locally before any edit.

### Failure 1 — Compose config validation without a `.env`
`apps/api/tests/test_compose_scenario_api.py::test_scenario_profile_compose_config_is_valid`
runs `docker compose --env-file .env.example -f infra/docker-compose.yml
--profile scenario config -q`. The `--env-file` flag only controls
*interpolation*; `infra/docker-compose.yml` additionally declares
`env_file: ../.env` on the `api`, `scenario-api`, `smoke` and `scheduler`
services, and Compose validates a referenced `env_file` even when the
variables it interpolates come from `.env.example`. A GitHub checkout has no
`.env` (it is gitignored), so the render fails.

Reproduced in a scratch directory that mimics a clean checkout (compose file
+ tracked `.env.example`, **no** `.env`):
```
$ docker compose --env-file .env.example -f infra/docker-compose.yml --profile scenario config -q
env file /tmp/ci-repro/.env not found: stat /tmp/ci-repro/.env: no such file or directory
```
The same directory with `.env` created from `.env.example`:
```
$ cp .env.example .env && docker compose --env-file .env.example -f infra/docker-compose.yml --profile scenario config -q
EXIT=0
```

### Failure 2 — smoke registry path resolution
`apps/api/tests/test_smoke_registry.py` resolved the checkout fallback as
`Path(__file__).resolve().parents[2] / "config" / "services.yaml"`.
`parents[2]` of `apps/api/tests/test_smoke_registry.py` is `apps/`, which has
no `config/` directory; the registry is at the repository root, `parents[3]`.

Reproduced on the host (image path `/app/config/services.yaml` absent):
```
$ cd apps/api && python -m pytest tests/test_smoke_registry.py -q
FAILED tests/test_smoke_registry.py::test_shipped_registry_loads
  app.smoke.registry.SmokeRegistryError: registry file not found:
  /home/kennyh/Documents/Kerjaan/ai-incident-investigator/apps/config/services.yaml
FAILED tests/test_smoke_registry.py::test_shipped_registry_checks_assert_on_the_body
2 failed, 11 passed
```
The container image masks this: the dev image copies `config/` to `/app/config`,
so the image path resolves and the checkout fallback is never taken.

## EXACT DIFF
### `.github/workflows/ci.yml` (backend job, +7 lines)
```diff
@@ -57,6 +57,13 @@ jobs:
+      # The Compose file references ../.env as a service env_file, and Compose
+      # refuses to render the file when that path is missing. A GitHub
+      # checkout has no .env, so create it from the tracked example file:
+      # synthetic development values only, no credentials.
+      - name: Create the example environment file
+        run: cp .env.example .env
+
         - name: Apply migrations
           working-directory: apps/api
           run: alembic upgrade head
```
The step runs at the repository root (no `working-directory:`), so `.env`
lands next to `.env.example` — exactly the path `infra/docker-compose.yml`
references as `../.env`. It sits after the install step and before the
migration and pytest steps.

### `apps/api/tests/test_ci_workflows.py` (+35 lines, 0 removed)
```diff
@@ -168,6 +168,41 @@ def test_backend_import_path_covers_the_repository_root() -> None:
+def test_backend_job_creates_the_example_env_file_before_the_tests() -> None:
+    """A GitHub checkout has no ``.env``, but Compose validates the one the
+    service references.
+
+    ``infra/docker-compose.yml`` declares ``env_file: ../.env``; Compose
+    refuses to render the file when that path is missing, so the Compose
+    contract test fails. The job copies the tracked example file - synthetic
+    values only, no secrets.
+    """
+
+    backend = CI["jobs"]["backend"]
+    steps = _steps(backend)
+
+    env_index = next(
+        (
+            index
+            for index, step in enumerate(steps)
+            if "cp .env.example .env" in step.get("run", "")
+        ),
+        None,
+    )
+    pytest_index = next(
+        index for index, step in enumerate(steps) if "pytest" in step.get("run", "")
+    )
+
+    assert env_index is not None, "the backend job must create .env"
+    assert env_index < pytest_index, ".env must exist before the tests run"
+
+    # Exactly the tracked example file, copied to the repository root.
+    assert steps[env_index]["run"].strip() == "cp .env.example .env"
+
+    # No secret is involved: the step reads the committed example file only.
+    assert "secrets." not in steps[env_index]["run"]
+
+
```

### `apps/api/tests/test_smoke_registry.py` (+32 lines, −4 lines)
```diff
@@ -19,10 +19,19 @@ from app.smoke import (
-# outside the image.
-REGISTRY_PATH = Path("/app/config/services.yaml")
-if not REGISTRY_PATH.is_file():
-    REGISTRY_PATH = Path(__file__).resolve().parents[2] / "config" / "services.yaml"
+# outside the image: config/services.yaml lives at the repository root, which
+# is parents[3] of this file (apps/api/tests/test_smoke_registry.py).
+# parents[2] is `apps/`, which has no config/ directory - that was the bug.
+IMAGE_REGISTRY_PATH = Path("/app/config/services.yaml")
+
+_PARENTS = Path(__file__).resolve().parents
+CHECKOUT_REGISTRY_PATH = (
+    _PARENTS[3] / "config" / "services.yaml" if len(_PARENTS) > 3 else None
+)
+
+REGISTRY_PATH = (
+    IMAGE_REGISTRY_PATH if IMAGE_REGISTRY_PATH.is_file() else CHECKOUT_REGISTRY_PATH
+)
@@ -40,6 +49,25 @@ services:
+def test_shipped_registry_path_exists_and_is_the_repository_config() -> None:
+    """The shipped registry must resolve to a file that exists.
+
+    Outside the container image the registry is the repository-root
+    ``config/services.yaml``; ``parents[2]`` (``apps/``) has no config
+    directory, which made the shipped-registry tests fail in CI.
+    """
+
+    assert REGISTRY_PATH is not None
+    assert REGISTRY_PATH.is_file()
+    assert REGISTRY_PATH.name == "services.yaml"
+
+    if REGISTRY_PATH is not IMAGE_REGISTRY_PATH:
+        assert CHECKOUT_REGISTRY_PATH is not None
+        # The repository root holds the Makefile; apps/ does not.
+        assert (CHECKOUT_REGISTRY_PATH.parent.parent / "Makefile").is_file()
+        assert CHECKOUT_REGISTRY_PATH.parent.name == "config"
+
+
```

The existing shipped-registry tests (`test_shipped_registry_loads`,
`test_shipped_registry_checks_assert_on_the_body`) are untouched — they now
run against the real file instead of failing to open it. The new test adds an
explicit existence and location assertion on top; it does not weaken them.

## RED
New assertions written before the fixes.

Workflow contract (new `.env` step assertion), before `ci.yml` was touched:
```
$ cd apps/api && PYTHONPATH=… DATABASE_URL=… python -m pytest tests/test_ci_workflows.py tests/test_smoke_registry.py -q -p no:cacheprovider
FAILED tests/test_ci_workflows.py::test_backend_job_creates_the_example_env_file_before_the_tests
1 failed, 35 passed, 1 warning in 3.42s
```
Failure reason: `env_index is None` — the backend job had no `.env` creation
step, i.e. exactly the CI failure.

Registry path (the reproduction above was taken before the edit):
`test_shipped_registry_loads` and `test_shipped_registry_checks_assert_on_the_body`
failed with `registry file not found: …/apps/config/services.yaml`.

## GREEN
```
$ cd apps/api && PYTHONPATH=… DATABASE_URL=… python -m pytest tests/test_ci_workflows.py tests/test_smoke_registry.py -q -p no:cacheprovider
36 passed, 1 warning in 3.35s
```

Targeted set including the Compose contract test that failed in CI and the
other smoke test module that resolves the registry the same way:
```
$ cd apps/api && PYTHONPATH=… DATABASE_URL=… python -m pytest \
    tests/test_ci_workflows.py tests/test_smoke_registry.py \
    tests/test_compose_scenario_api.py tests/test_smoke_runner.py -q -p no:cacheprovider
85 passed, 1 warning in 7.60s
```

YAML parse (both workflow files):
```
.github/workflows/ci.yml parsed ok, jobs: ['backend', 'frontend', 'containers']
.github/workflows/publish.yml parsed ok, jobs: ['ci-gates', 'publish']
backend steps:
   Checkout | None
   Set up Python 3.12 | None
   Install API dependencies | None
   Create the example environment file | None
   Apply migrations | apps/api
   Run backend tests | apps/api
```

`git diff --check` → exit 0 (no whitespace errors).

## MUTATION CHECK (proof the new assertions bite)
Each mutation applied to the real file, the relevant test run, file restored
(`RESTORED_OK True True`, `UNCAUGHT: []`):

| Mutation | Result |
|---|---|
| remove the `.env` creation step from `ci.yml` | CAUGHT |
| change the copy source to `cp .env.production .env` | CAUGHT |
| move the `.env` step after the pytest step | CAUGHT |
| revert the registry fallback to `parents[2]` | CAUGHT |

## ASSUMPTIONS
- `.env.example` is tracked (`git ls-files .env.example` → present) and `.env`
  is gitignored (`.gitignore:2`). Creating `.env` in CI therefore adds no
  tracked-file churn and never leaks a credential: the example file holds
  only synthetic development values.
- The copy step runs at the repository root because it declares no
  `working-directory:`; the job's default working directory is the GitHub
  workspace. `.env` therefore lands beside `.env.example`, which is the path
  `infra/docker-compose.yml` references as `../.env` (relative to `infra/`).
- The step is placed before both the migration and the pytest steps, so the
  file exists for anything that renders Compose.
- The container image layout is unchanged: the dev image copies `config/` to
  `/app/config`, so inside the image `IMAGE_REGISTRY_PATH` still resolves and
  `CHECKOUT_REGISTRY_PATH` is unused. In that layout the test file sits at
  `/app/tests/test_smoke_registry.py`, which has only three parents, so
  `len(_PARENTS) > 3` is false and `CHECKOUT_REGISTRY_PATH` is `None` — the
  new test's `if REGISTRY_PATH is not IMAGE_REGISTRY_PATH:` branch is skipped
  there, and no `IndexError` can occur.
- The repository-root registry is identified by the presence of the `Makefile`
  (the same sentinel the other repository-tool tests use), so `apps/` can
  never be mistaken for the root.
- The third failure / the 2 skips in run 47060500730 are outside this task's
  evidence and were not investigated here.

## COVERAGE LIMITS
- The workflow was not executed on GitHub; the fix was validated by parsing
  the YAML and by reproducing the Compose render failure in a scratch
  clean-checkout directory, before and after creating `.env`.
- Only the four targeted test modules were run (85 tests). The full suite and
  Docker builds were not run, by instruction.
- The smoke-registry fix was validated on the host (checkout layout). The
  container-image layout was reasoned about statically (`/app/tests` → three
  parents), not executed, because no image build was run.
- `actionlint` was not available; no schema validator was run.
- `git diff --check` was run on the whole tree, which includes two unrelated
  dirty files (`.loop/state.md`, `eval/results/latest.json`) that were not
  modified by this task.
