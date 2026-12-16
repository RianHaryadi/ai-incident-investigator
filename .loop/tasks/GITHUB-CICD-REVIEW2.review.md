VERDICT: PASS

# GitHub CI/CD static review — GITHUB-CICD-REVIEW2

Scope: `.github/workflows/ci.yml`, `.github/workflows/publish.yml`,
`infra/docker-compose.prod.yml`, `apps/api/tests/test_ci_workflows.py`,
`apps/api/tests/test_prod_compose_images.py`. Static only — no test runs,
no network/GitHub API, no Docker, no `.env` inspection, no source edits.

## EVIDENCE

### 1. Reusable-call syntax and permissions — legal
- `ci.yml:9` declares `workflow_call:` (null value) alongside `pull_request` / `push` — valid trigger set.
- `publish.yml:21-25`: `ci-gates` job is a pure reusable-workflow call — `uses: ./.github/workflows/ci.yml`
  with only `name` + `permissions`. No `runs-on`, no `steps`, no `with`, no `secrets` (the called
  workflow needs none). This is the legal shape for `jobs.<id>.uses`.
- `publish.yml:29-30`: `publish` job declares `needs: [ci-gates]`, so no image is pushed until the
  called CI workflow succeeds.
- `ci.yml:12-13` `permissions: contents: read`; `publish.yml:10-12` `permissions: {contents: read, packages: write}`.
  Called-workflow permissions are capped by the caller (`ci-gates` grants only `contents: read`), so the
  called workflow cannot escalate — the effective intersection is `contents: read`. Least privilege holds.
- Concurrency groups are namespace-separated: `ci.yml:16` uses `ci-${{ github.workflow }}-${{ github.ref }}`,
  so the push-triggered run (`CI`) and the publish-triggered call (`Publish`) land in different groups —
  a new push to `main` cannot cancel the release gates. `publish.yml:16` sets `cancel-in-progress: false`
  so two pushes to `main` queue instead of cancelling.

### 2. DB URL valid and aligned with the synthetic Postgres service — yes
- Service (`ci.yml:24-37`): `postgres:16`, `POSTGRES_DB=incident_ci_db`, `POSTGRES_USER=incident_ci`,
  `POSTGRES_PASSWORD=incident_ci_password`, port `5432:5432`, healthcheck `pg_isready -U incident_ci -d incident_ci_db`.
- `ci.yml:39`: `DATABASE_URL: postgresql+psycopg://incident_ci:incident_ci_password@localhost:5432/incident_ci_db`.
- Every credential component matches the service env exactly; host/port match the mapped port (job runs on the
  runner VM, so `localhost` is correct); driver `postgresql+psycopg` is a valid SQLAlchemy URL; db name matches
  `POSTGRES_DB`. Synthetic only — no production credential reaches CI.

### 3. Action contexts, targets, tags — plausible
- All five third-party actions are pinned to full 40-hex SHAs, matching the regex the test enforces
  (`test_ci_workflows.py:48`): checkout `11d5960…` (v4.2.2), setup-python `a26af69b…` (v5.6.0),
  setup-node `49933ea5…` (v4.4.0), setup-buildx `8d2750c6…` (v3.11.1), build-push-action `10e90e36…` (v6.18.0),
  login-action `c94ce9fb…` (v3.5.0).
- `ci.yml:105-125`: build-only, `push: false`, `provenance: false`, distinct GHA cache scopes (`api`, `web`),
  `context: .` with `file: infra/docker/*.Dockerfile` after checkout — correct.
- `publish.yml:48-74`: `push: true`, `provenance: false`, tags `…:${{ github.sha }}` (immutable) plus `:main`
  (moving), cache scopes matching CI. Image names are lowercase and under the expected
  `ghcr.io/rianharyadi/ai-incident-investigator-{api,web}` namespace.
- `publish.yml:39-44`: GHCR login via `username: ${{ github.actor }}` + `password: ${{ secrets.GITHUB_TOKEN }}` —
  the standard token flow for the `packages: write` scope already granted.

### 4. No deploy, no production secrets — confirmed
- `ci.yml` contains no `secrets.`, no `coolify`, no `ssh` (`ci.yml` has no deploy step of any kind).
- `publish.yml` contains no `coolify`, no `ssh`, no `deploy`; the only secret reference is `secrets.GITHUB_TOKEN`.
  Images are built and pushed to GHCR; nothing is deployed to a host and no production credential is read.

### 5. Compose image variables cover migrate / api / smoke / scheduler / web — yes
- `${API_IMAGE:?}` → `migrate` (`docker-compose.prod.yml:61`), `api` (`:94`), `smoke` (`:151`), `scheduler` (`:170`).
- `${WEB_IMAGE:?}` → `web` (`:189`).
- Every app service has `pull_policy: always` and no `build:` key — the host never builds.
  `db` uses `postgres:16` directly (`:37`). `migrate` is gated on `service_completed_successfully`
  (`:131-132`), so a failed migration cannot leave the API on an old schema.

### 6. Tests meaningfully enforce the contract — mostly, with gaps (see ISSUES)
Enforced: least-privilege permissions, cancel-in-progress, Postgres 16 + healthcheck + synthetic-only creds,
dev-install/alembic/pytest presence, no docker-compose in the backend job, Node 22 + `npm ci`/`test`/`build`,
containers job needs both test jobs and never pushes, cache-scope separation, SHA pinning of every third-party
action, publish trigger set, `ci-gates` reusable call + `needs` ordering, `GITHUB_TOKEN` for GHCR, immutable
sha + `main` tags under the expected namespace, no deploy/coolify/ssh, and (for Compose) the API-image family,
the web image, absence of any `build:` key, `postgres:16`, and a rendered-config parse with placeholders.

## ISSUES

Non-blocking. No defect here is decisive enough to fail the acceptance set.

1. MEDIUM — `publish.yml:7` + `publish.yml:58,72`: `workflow_dispatch` permits publishing from any selected ref,
   and the build pushes the moving `:main` tag unconditionally. Dispatching from a feature branch would overwrite
   `ghcr.io/rianharyadi/ai-incident-investigator-{api,web}:main` with a non-main build. Suggest gating the `:main`
   tag on `github.ref == 'refs/heads/main'` (or publishing only the immutable SHA tag on manual dispatch).
   `test_ci_workflows.py:175-180` currently enshrines the trigger set without constraining the tag.
2. MEDIUM — `test_ci_workflows.py:66-72`: no assertion that `ci.yml` declares the `workflow_call` trigger.
   Deleting `workflow_call:` from `ci.yml` breaks `publish.yml:25` at runtime while every workflow test still passes.
   Add `assert "workflow_call" in triggers`.
3. MEDIUM — `test_ci_workflows.py:183-188`: the reusable-call shape is only checked via `uses`/`needs`.
   Nothing asserts the `ci-gates` job omits `steps`/`runs-on` (illegal combination that GitHub rejects), nor that
   `publish.yml`'s `ci-gates` grants no `packages: write`.
4. MEDIUM — no test ties `ci.yml`'s `DATABASE_URL` to the Postgres service credentials/port, even though that
   alignment is the single most breakable part of the CI job (a typo'd password produces a connection error, not a
   test failure). `test_ci_workflows.py:83-93` only inspects the service env.
5. LOW — `test_ci_workflows.py:104-108` collects `working-directory` into a set and asserts `"apps/api" in it`,
   so it does not prove the `alembic`/`pytest` steps carry that directory — a misplaced `alembic upgrade head`
   would still pass. Assert per-step instead.
6. LOW — `infra/docker-compose.prod.yml:19` lists `DATABASE_URL` as required operator input but never states that
   it must point at the compose service host `db:5432` (the test's placeholder does:
   `test_prod_compose_images.py:57`). A wrong host in the secret store breaks every app service.

## COVERAGE LIMITS
- Static reading only. No workflow was executed, no linter/schema validator (actionlint) was run, no Docker build
  or `docker compose config` was executed.
- Pinned action SHAs and their trailing `# vX.Y.Z` comments could not be verified against upstream releases
  (no network); the SHAs are well-formed 40-hex and consistent with the declared major versions.
- Docker build stages `runtime` (api.Dockerfile) and `prod` (web.Dockerfile) could not be confirmed to exist —
  those files were outside the permitted read list. A missing stage fails loudly in the `containers` job.
- Presence of `alembic`, `scripts.run_smoke`, and `scripts.run_scheduler` inside the runtime image was not verified.
- `apps/api/pyproject.toml`, `alembic.ini`, `apps/web/package-lock.json`, and `apps/api` test layout were not read;
  `pip install -e "apps/api[dev]"` and `npm ci` are assumed satisfiable.
- `.env` was not inspected and no secret values were checked beyond what the compose file itself references.
- The `requesting-code-review` skill named in the task is not installed in this environment, so the review used
  the acceptance criteria in the task text directly.
