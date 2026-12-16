STATUS: done

# GITHUB-CICD — GitHub-hosted CI + GHCR publishing (no deploy)

## SKILLS LOADED
- `test-driven-development` (hermes, software-development/test-driven-development v1.1.0)
- `github` (hermes, software-development/github v2.0.0)

## FILES CHANGED
| File | Status | Purpose |
|---|---|---|
| `.github/workflows/ci.yml` | new | CI on PR + push `feat/**`/`main`; backend test job (PostgreSQL 16 service + healthcheck, Python 3.12, `pip install -e "apps/api[dev]"`, `alembic upgrade head`, `pytest -q` from `apps/api`), frontend job (Node 22, `npm ci`, `npm test -- --run`, `npm run build`), container-build job after tests (Buildx, API `runtime` + web `prod`, `push: false`, `cache-from/to type=gha` with distinct scopes `api`/`web`) |
| `.github/workflows/publish.yml` | new | `push` to `main` + `workflow_dispatch` only; `ci-gates` job calls `./.github/workflows/ci.yml` so an untested commit is never published; `publish` job logs into GHCR with built-in `GITHUB_TOKEN` and pushes `ghcr.io/rianharyadi/ai-incident-investigator-{api,web}:${github.sha}` plus `:main` |
| `infra/docker-compose.prod.yml` | modified | every API-family `build:` (migrate/api/smoke/scheduler) replaced by `image: ${API_IMAGE:?API_IMAGE is required}` + `pull_policy: always`; `web` replaced by `image: ${WEB_IMAGE:?WEB_IMAGE is required}` + `pull_policy: always`; `db` stays `postgres:16`; no `build:` key remains on any service; header comment documents `API_IMAGE`/`WEB_IMAGE` as required |
| `apps/api/tests/test_prod_compose_images.py` | new (continued from stopped fallback worker) | production Compose image-only contract + placeholder render |
| `apps/api/tests/test_ci_workflows.py` | new | CI/publish workflow contract |
| `.loop/tasks/GITHUB-CICD.result.md` | new | this artifact |

All third-party actions pinned to full commit SHAs (checkout `11d5960a…` v4.2.2, setup-python `a26af69b…` v5.6.0, setup-node `49933ea5…` v4.4.0, setup-buildx `8d2750c6…` v3.11.1, login `c94ce9fb…` v3.5.0, build-push `10e90e36…` v6.18.0). SHAs resolved live from the GitHub API and each `action.yml` input schema checked.

Not touched: `.loop/state.md`, `.loop/tasks/*`, `eval/results/latest.json`, `apps/api/uv.lock`, `eval/tests/test_log_forwarder.py`, `scripts/log_forwarder.py`, `packages/investigator-client-{py,ts}/`. No push, no merge, no deploy, no commit.

## DESIGN
- CI is the only gate. `publish.yml` does not re-implement the tests: it calls `ci.yml` through `workflow_call` (`ci-gates`) and the `publish` job `needs: ci-gates`. An untested SHA cannot reach the registry.
- Least privilege: `ci.yml` has `permissions: contents: read`; `publish.yml` has `contents: read` + `packages: write`; the `ci-gates` call site narrows back to `contents: read`. No `secrets.*` other than the built-in `secrets.GITHUB_TOKEN` for GHCR. No SSH, no Coolify token, no deploy job.
- Concurrency: `ci-${{ github.workflow }}-${{ github.ref }}` with `cancel-in-progress: true`; publish group does not cancel (a publish must finish once started).
- Backend job uses the PostgreSQL 16 service container with a `pg_isready` healthcheck and synthetic credentials only (`incident_ci`/`incident_ci_password`/`incident_ci_db`); no production secret is referenced.
- Prod Compose is now image-only: the VPS pulls `API_IMAGE`/`WEB_IMAGE` from GHCR, the same API image serves migrate/api/smoke/scheduler, `pull_policy: always` so a retag is picked up on restart.
- Image tags: immutable `${github.sha}` is the deploy source of truth, `main` is the moving tag. Names are lowercase (`ghcr.io/rianharyadi/ai-incident-investigator-api`, `…-web`).

## RED-GREEN
1. RED — `apps/api/tests/test_prod_compose_images.py` written against the unmodified Compose: `6 failed, 1 passed`. Failures were the real gaps: `KeyError: 'image'` (services had `build:` and no `image`), missing `pull_policy`, and the `docker compose config` render failing on the missing `image` key.
2. GREEN — after the Compose change: `7 passed, 1 warning` (same command).
3. `apps/api/tests/test_ci_workflows.py`: written together with the workflow files, so no separate RED capture; result `15 passed, 1 warning`. The assertions are strict (SHA pinning, triggers, permissions, concurrency, service healthcheck, SHA/main tags, no deploy/SSH/Coolify) — they would fail on a drifted workflow, but the failing-side evidence was not captured.
4. Targeted file rerun of the one flaky suite failure: `tests/test_detection.py` alone → `16 passed`.
5. Suite rerun with the two new test files temporarily removed: `1 failed, 402 passed, 3 skipped` — a *different* test failed (`test_smoke_detection.py::test_internal_error_observations_create_one_incident_with_internal_error_evidence`). The failing test changes between runs and both failures come from the alerting path failing to resolve the `alert-collector` host in this environment, i.e. the flake is pre-existing and independent of this change.

## GATES
| Gate | Result |
|---|---|
| `pytest tests/test_prod_compose_images.py` | PASS — 7 passed |
| `pytest tests/test_ci_workflows.py` | PASS — 15 passed |
| `make test` (full API suite + web) | NOT CLEAN — `1 failed, 402 passed, 3 skipped`. Failure is a pre-existing environment flake (alert webhook to `alert-collector:8099`, host unresolvable in this container); reproduced with my new test files removed, and the failing test differs between runs. Frontend half of `make test` did not report a failure in the captured output. |
| `make build` (Docker image build) | NOT RUN — inspection was stopped by the user before this gate executed. |
| `docker compose -f infra/docker-compose.prod.yml config` with placeholder env | PASS — covered by `test_docker_compose_renders_the_production_stack` (ran inside the suite, real `docker compose` render, exit 0, images resolved to the placeholders). |
| YAML parse of both workflows | PASS — `yaml.safe_load` in the workflow contract test (note: PyYAML reads the `on:` key as boolean `True`; the test handles that). |

## TESTS NOT COMPLETED
- `make build` (full Docker image build of the API image) — not executed.
- A final full-suite run with the new test files in place and green — not executed; the suite was stopped mid-run.
- Real end-to-end verification of the workflows on GitHub (no push performed, by instruction).

## BLOCKER
None for the implementation. Two gates remain unproven locally because inspection was halted:
1. `make build` was never run.
2. `make test` is not green, but the failure is pre-existing and environment-caused (alerting cannot reach the `alert-collector` compose host from the test container), reproduced with the new test files removed and hitting a different test each run — not a regression from this change.

## REQUIRED GITHUB SETTINGS
- Repository → Actions → General → Workflow permissions: "Read and write permissions" is **not** required for `GITHUB_TOKEN` package writes to GHCR (the workflow requests `packages: write` explicitly), but the default token permission must not be set to "Read repository contents and packages permissions" only for the publish job — keep the per-workflow `permissions:` blocks as written.
- The repo is **private**: GHCR packages created by the first publish are private by default. The VPS must authenticate to `ghcr.io` (PAT with `read:packages`, or `docker login ghcr.io` with a token) — the image references in `API_IMAGE`/`WEB_IMAGE` will otherwise fail to pull. Alternatively link the packages to the repository (Package settings → "Manage package access") and grant the deploying identity read access.
- No secrets to configure: publish uses the built-in `GITHUB_TOKEN`; CI uses synthetic DB credentials only.
- Keep `main` protected; publish only fires on `main` and on manual `workflow_dispatch`.

## NOTES
- The stopped fallback worker had already landed `apps/api/tests/test_prod_compose_images.py`; it was inspected and continued (repo-root discovery hardened to a sentinel walk with an explicit skip reason, comment-stripped placeholder renderer added, plus a real `docker compose config` render test). It was not overwritten blindly.
- `apps/api/tests/test_ci_workflows.py` and `apps/api/tests/test_prod_compose_images.py` are new untracked files; they must be `git add`ed when the parent commits (nothing was committed here).
- `pull_policy: always` means the production host re-pulls on every `up`; that is intended (the `:main` tag can move) but it also means the host needs registry credentials in place before the next `docker compose pull`.
- `ponytail:` `ci.yml` carries a `workflow_call` trigger purely so `publish.yml` can reuse it as the release gate. If the parent prefers a separate reusable workflow file, move that trigger into `.github/workflows/gate.yml` and point `ci-gates` at it — no other change needed.
- `ponytail:` the CI backend job runs the whole `apps/api/tests` tree, which includes the local Compose-contract tests that shell out to `docker` (present on GitHub runners). No `docker compose` is used for the test database itself — the PostgreSQL service container replaces it.
