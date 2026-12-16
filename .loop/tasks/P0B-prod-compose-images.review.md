VERDICT: FAIL

Scope reviewed (read-only, no source edited, no commit/push/deploy, no `.env` or secret read):
`infra/docker-compose.prod.yml`, `infra/docker/api.Dockerfile`, `infra/docker/web.Dockerfile`,
`infra/docker/nginx.conf`, `infra/docker/web-entrypoint.sh`, `scripts/check_prod_config.py`,
plus the neighbouring local `infra/docker-compose.yml` for local-compatibility impact.

====================================================================
EVIDENCE
====================================================================

E1 — Static self-check passes.
`python3 scripts/check_prod_config.py` → `OK: production compose + image checks passed` (exit 0).
The checker asserts the intended contract: exact service set {db,migrate,api,scheduler,web}, no
alert-collector, no host `ports` on any service, `expose` 8000/80, `${VAR:?msg}` for the six
mandatory API vars + operator key + basic-auth pair + three POSTGRES vars, `APP_ENV=production`
on api and migrate, `INVESTIGATION_AUTO_TRIGGER=true`, `migrate → service_completed_successfully`
→ `api → service_healthy` → `scheduler/web`, `restart: unless-stopped` (migrate `no`), persistent
pg volume, an external network joined by api but not db, api runtime stage without dev extras and
without `tests/eval/scenarios/packages`, non-root `USER` in both runtime and prod stages,
`auth_basic` present, exactly one `auth_basic off` (on `= /healthz`), `include /tmp/nginx-auth/*.conf;`,
`try_files $uri =404;`, `resolver`, and an entrypoint that never echoes the password.

E2 — Both compose files parse and validate.
`docker compose -f infra/docker-compose.prod.yml config -q` → exit 0 (with dummy placeholder values
supplied inline, no `.env` read). `docker compose -f infra/docker-compose.yml config -q` → exit 0.
YAML parse of the prod file: services `api, db, migrate, scheduler, web`;
networks `default` (bridge) + `investigator` (`name: ${INVESTIGATOR_NETWORK_NAME:-investigator-internal}`,
`external: true`).

E3 — Mandatory-variable enforcement is real, not decorative.
Dropping only `OPERATOR_API_KEY` →
`error while interpolating services.api.environment.OPERATOR_API_KEY: required variable OPERATOR_API_KEY is missing a value`,
and the same for `services.migrate` and `services.scheduler`. Compose refuses to render the stack
before anything starts.

E4 — Migration ordering is correct and the migration assets work in the runtime image.
`api.Dockerfile:9-39` (runtime target) copies `apps/api/migrations` → `/app/migrations` and
`apps/api/alembic.ini` → `/app/alembic.ini` (`script_location = migrations`, `prepend_sys_path = .`),
runs `pip install .` (runtime deps only, no `[dev]`), `chown -R app:app /app`, `USER app`.
`docker build --target runtime` succeeded; inside that image `alembic heads` → `0004_incident_lifecycle (head)`.
Compose gates: `migrate` depends on `db: service_healthy`; `api` depends on
`migrate: service_completed_successfully` (docker-compose.prod.yml:70-72, 103-107); `scheduler` and
`web` depend on `api: service_healthy` (139-141, 163-165).

E5 — Tahap 0 contract is honoured by the prod API env (compose.prod.yml:82-96).
`APP_ENV=production`, `DATABASE_URL`/`LLM_PROVIDER`/`LLM_MODEL`/`LLM_API_KEY`/`INGEST_API_KEY`/
`OPERATOR_API_KEY` all via `${VAR:?...}` → the `ProductionConfigError` validator in
`app/core/config.py` cannot be satisfied by a default, so the API fails fast rather than silently
starting with a mock provider or a development database. `INVESTIGATION_AUTO_TRIGGER=true` is set by
compose (not by the validator), matching the lead's contract.

E6 — Readiness is now a real gate for the container healthcheck.
`docker-compose.prod.yml:108-119` probes `/health/ready` with urllib. Tahap 0 made that endpoint check
`SELECT 1` **and** Alembic head-vs-DB, so a stale or empty schema marks the API unhealthy and the
downstream `scheduler`/`web` never start. `/health/live` still touches neither DB nor migration.

E7 — Import resolution inside the runtime image resolves the migration assets correctly.
`pip install .` puts a copy of the `app` package in `/usr/local/lib/python3.12/site-packages/app`
(packaging `include = ["app*"]`), while `/app/app` also exists. Simulating the uvicorn console script
(sys.path[0] = script dir, then `app_dir=""` inserted at position 0 — uvicorn/main.py:569-570):
`app.__file__ = /app/app/__init__.py` → `migrations dir = /app/migrations exists = True` →
`_expected_migration_heads()` → `{'0004_incident_lifecycle'}`. Same for the `migrate` job via
`prepend_sys_path = .`. So the readiness path is not broken in this image.

E8 — Local compose compatibility holds for the web image.
`web.Dockerfile` declares `spa → prod → local`; the **last** stage is `local`, so `docker compose
build web` (local compose, no `target:`) builds `FROM nginx:1.27-alpine` with the SPA + hardened
`nginx.conf`, root nginx on port 80, matching the local mapping `${WEB_PORT:-8012}:80`. The prod
compose pins `target: prod` (docker-compose.prod.yml:147-150). The local stage does not install
`web-entrypoint.sh`, so no auth snippet exists locally and the dashboard stays open — which is the
documented local behaviour (nginx.conf:16-20). `include /tmp/nginx-auth/*.conf;` is a glob include
and does not fail when the directory is absent.

E9 — Non-root posture is real in both images.
api runtime: `USER app` after `useradd --uid 10001` (api.Dockerfile:18, 33-35). web prod:
`nginxinc/nginx-unprivileged:alpine` with `USER nginx` (web.Dockerfile:20-28) plus
`cap_add: NET_BIND_SERVICE` for the privileged port (docker-compose.prod.yml:158-162). The
`migrate` one-shot runs the same non-root runtime image and only reads migration files.
`db` is not attached to the external network; only `api` is (docker-compose.prod.yml:45-46, 121-123).

E10 — Basic auth fails closed and never prints the credential.
`web-entrypoint.sh:15-18` exits 1 when user or password is empty; `:24-31` prefers `mkpasswd -m sha512`
then `openssl passwd -6 -stdin`, and exits 1 when neither exists; `:33-34` writes the htpasswd file under
`umask 077`; `:37-40` writes the `auth_basic` snippet; `:43` runs `nginx -t` before serving.
`check_prod_config.py` asserts the entrypoint contains both variable names, contains `exit 1`, and does
**not** match `echo[^\n]*$DASHBOARD_BASIC_AUTH_PASSWORD`.

E11 — Local `make test-api` currently fails with the *cached* image, and rebuilds fix it.
`docker compose -f infra/docker-compose.yml run --rm api pytest --version` →
`exec: "pytest": executable file not found in $PATH` (also observed earlier as the same error for
`pytest tests/...`). Root cause is the stale cached `dev` layer built when `pip install ".[dev]"` ran
as the `app` user (console script landed outside `PATH`). The current `dev` stage sets `USER root`
before `pip install ".[dev]"` and `USER app` after (api.Dockerfile:42-57). Verified on a
`--no-cache` build of the same Dockerfile: `pytest 8.4.2` runs, `/usr/local/bin/pytest` present,
`python -m pytest tests/test_readiness.py tests/test_production_config.py` → `26 passed`,
full suite → `156 passed`, `eval/tests` → `16 passed`. So the Dockerfile is correct; the failure is
cache staleness, and it will bite whoever pulls this diff without a rebuild.

====================================================================
ISSUES
====================================================================

I1 — CRITICAL, UNVERIFIED: the web prod image may contain no password-hashing tool, which would
crash-loop the dashboard at startup.
`web-entrypoint.sh:24-31` needs `mkpasswd` (apache2-utils) or `openssl` (the CLI). The base is
`nginxinc/nginx-unprivileged:alpine`; neither package is installed by the Dockerfile, and the
`nginx:alpine` family ships libssl rather than the `openssl` CLI, while `mkpasswd` is absent by
default. If neither binary exists, the entrypoint hits the `exit 1` branch ("no password hashing tool
available in the image"), the container dies, `restart: unless-stopped` turns it into a crash loop, and
the whole dashboard is down while the API looks healthy. I could not confirm either way: the
`docker build --target prod` for the web image was rejected by the operator before it ran, so the tool
availability inside the actual prod image is **not established**. This single unknown can take the
deployment down, so the verdict cannot be PASS.
Fix direction: install the hashing tool explicitly in the `prod` stage (e.g. `apk add --no-cache
apache2-utils` or `libssl`), or replace the dependency with a hashing path that is guaranteed present
in the base image, and add a build-time assertion (`command -v mkpasswd || command -v openssl`) so the
failure is caught at build, not at first request.

I2 — HIGH: compose and the Tahap 0 validator disagree about alert channels, which is a
deployment-blocking trap rather than a documented requirement.
`docker-compose.prod.yml:18-19` documents `ALERT_TELEGRAM_BOT_TOKEN, ALERT_TELEGRAM_CHAT_ID,
ALERT_WEBHOOK_URL` as **Optional**, and lines 67-69 / 92-94 give them empty defaults
(`${VAR:-}`). But `app/core/config.py` (`_production_config_problems`) requires at least one complete
alert channel and rejects a half-configured Telegram pair. The same validator runs for the `migrate`
job, because `migrations/env.py` imports `app.core.config` and reads `DATABASE_URL` from the same
`Settings`. Consequence: an operator who follows the compose documentation exactly and leaves all
three empty gets `ProductionConfigError` at container start for **both** `migrate` and `api` — the
stack never comes up, and the error names `ALERT_WEBHOOK_URL` rather than the compose mistake that
was made. Compose must require at least one complete channel (or the validator must exempt the
migration job), and the header comment must be corrected.

I3 — MEDIUM: the web service has no healthcheck, although the nginx config advertises one.
`nginx.conf:34-40` exposes an unauthenticated `= /healthz` explicitly "for the container healthcheck",
but `docker-compose.prod.yml:146-168` defines no `healthcheck:` for `web`, and
`check_prod_config.py` does not assert one. The endpoint is therefore dead weight in prod, and the
`web` service cannot be health-gated by the platform. Either add the healthcheck
(`wget -qO- http://127.0.0.1/healthz` in the nginx-unprivileged image) and assert it in the checker, or
drop the `/healthz` location and the claim that it serves the healthcheck.

I4 — MEDIUM: the runtime image ships two copies of the `app` package, and the readiness contract
depends on which one wins the import.
`pip install .` installs `app` into site-packages while `/app/app` also exists (E7). The migration
directory is then only reachable relative to the `/app` copy, so the readiness check resolves
`migrations` correctly only because uvicorn prepends the cwd (`app_dir=""` → `sys.path[0]=""`) and
`alembic` prepends `.` (`prepend_sys_path = .`). Any change of working directory, an absolute
`--app-dir`, or a `python -m` invocation from another directory resolves `app` to the site-packages
copy, where `site-packages/migrations` does not exist → `_expected_migration_heads()` raises →
`/health/ready` returns 503 → the API is permanently "unhealthy" and `scheduler`/`web` never start.
Fix direction: make the migration path explicit and independent of import resolution (e.g. an
`ALEMBIC_SCRIPT_LOCATION`/config setting, or a `migrations` package installed alongside `app`), and
add a regression test that imports the app the way the container does.

I5 — MEDIUM: `DATABASE_URL` and the three `POSTGRES_*` variables are two independent sources of
truth for one credential set.
`docker-compose.prod.yml:29-31` takes `POSTGRES_DB/USER/PASSWORD` for the `db` service, while line 61
(and 84) require a separate `DATABASE_URL`. Nothing verifies that the URL embeds the same user,
password and database name as the variables the `db` container was initialised with. A mismatch (for
example a rotated password in one place only) fails at runtime as a connection error, and for the
`migrate` job it fails *after* the API image is already up. Consider deriving `DATABASE_URL` from the
`POSTGRES_*` values in the compose file, or documenting that they must agree and adding a startup
assertion.

I6 — LOW: `check_prod_config.py` contains two fragile assertions that will misfire on innocent edits.
`FORBIDDEN_LITERAL` includes `"mock"` and is matched against the whole lower-cased compose text
(line 159-164), so any future comment mentioning a mock provider fails the check; and
`check("collector" not in compose_text, ...)` (line 203-205) matches the substring anywhere in the
file, not a service name. Both should be anchored to the parsed structure (service names, or specific
variable values) rather than raw text.

I7 — LOW: `scripts/check_prod_config.py` is a standalone script that is not wired into any gate.
`Makefile` has no target for it, CI does not exist in the repo, and the checker cannot catch I1 (it
only greps the entrypoint source), I2 (it does not know the Tahap 0 validator's alert rule), I3
(no web healthcheck assertion) or I5. A checker that is never executed and does not model the real
contract is documentation, not a control.

I8 — LOW: hardening gaps that are acceptable for an MVP but should be recorded.
No `read_only`, `no-new-privileges`, `cap_drop`, or resource limits on the api/migrate/db/web
services; `postgres:16` and the nginx base image are not pinned by digest; nginx sets no
`X-Frame-Options`/`X-Content-Type-Options`/`Strict-Transport-Security`; the `/healthz` endpoint is
unauthenticated (intended, but it is a public route on the same origin as the dashboard).
Also: the external network defaults to `investigator-internal` while the local stack and the existing
relay container use `investigator` — an operator must set `INVESTIGATOR_NETWORK_NAME=investigator` for
the relay to reach the prod API, and nothing in the compose file states that.

I9 — LOW: one-shot `migrate` semantics. `depends_on: service_completed_successfully` requires the
`migrate` container to be recreated to re-run. Compose re-runs it when its image changes, so a new
migration shipped in a rebuilt image is applied, but a rollback to an older image does not re-run the
migration, and `docker compose up` without `--force-recreate` will not re-apply an already-completed
job. This is inherent to the compose one-shot pattern; it needs an explicit operational note.

====================================================================
COVERAGE LIMITS
====================================================================

- The `web` **prod** image was never built: `docker build --target prod -f infra/docker/web.Dockerfile`
  was rejected by the operator before execution. Consequently I1 (presence of `mkpasswd`/`openssl` in
  the prod image), the nginx-unprivileged configuration sanity (`nginx -t` inside that image, its
  `user`/`pid`/`listen` defaults, whether `listen 80` binds as uid `nginx` with only
  `cap_add: NET_BIND_SERVICE`), and whether the base image's entrypoint is correctly bypassed are all
  UNVERIFIED. I1 alone is enough to block a PASS verdict.
- No container was started for the prod stack and the running local stack was not touched (no
  start/stop/recreate). The prod compose was only rendered with `config -q` and dummy placeholder
  values; no Coolify deployment semantics (label-based proxy routing to `expose`-only services,
  platform-injected env, domain/TLS termination) were exercised.
- Whether a Coolify/Traefik proxy can route to a service that publishes **no** `ports` and only
  `expose`s a port was not verified in this environment. The pattern is common but platform-specific;
  it needs one real deployment to confirm.
- `nginx -t` was not executed against the prod web image (same reason as the first item).
- The `migrate` job was verified only through `alembic heads` inside the runtime image; a real
  `alembic upgrade head` against a disposable database was not executed in this review.
- Coolify/CI/pipeline integration, secret-store wiring, log rotation and volume backup for `pgdata`
  are out of the reviewed file set and were not assessed.
- `scripts/check_prod_config.py` was run, but its own claims are static text assertions; they were
  spot-verified against the compose file (E1-E3), not proven mutation-resistant.
- No `.env` file was read and no credential value was printed; all placeholder values used for
  rendering checks were literals typed inline in the command.
- The `app` package behaviour analysed here (production validator, readiness/migration gate) belongs
  to Tahap 0 and was only read, not modified.

REASON FOR FAIL, IN ONE LINE: I1 — the web prod image's password-hashing dependency is unverified and
its absence would crash-loop the dashboard — plus I2, a documented contradiction between the prod
compose (alert channels optional) and the Tahap 0 production validator (one complete channel
required) that prevents the stack from starting at all when followed literally.
