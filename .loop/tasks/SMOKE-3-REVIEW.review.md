VERDICT: FAIL

# SMOKE-3-REVIEW — independent acceptance review of the Step 3 diff

Read-only review. No source/test/config file was edited, no git mutation, no live pilot
HTTP, no deploy/push, no shared/prod DB access, no secrets read or printed. Only this
artifact was written.

## SKILLS LOADED

| Skill | Source | Status |
|---|---|---|
| `requesting-code-review` | Hermes Brain MCP `hermes_skill_get` → `software-development/requesting-code-review/SKILL.md` (v2.1.1) | loaded (full body) |
| `security-audit` | Hermes Brain MCP `hermes_skill_get` → `software-development/security-audit/SKILL.md` (v1.1.0) | loaded (full body) |
| `database-backed-feature-development` | Hermes Brain MCP `hermes_skill_get` → `software-development/database-backed-feature-development/SKILL.md` | loaded (payload exceeded inline limit; read from the saved tool-result file — header, Audit-Only Report Shape, Procedure, Implementation gates) |

Skill rules applied: fail-closed verdict, every FAIL claim re-verified in code before
reporting, secret-hygiene sweep (name env vars, never values), no PASS from middleware
alone, "no agent verifies its own work" (this review is independent of the workers).

## FILES REVIEWED

In-scope Step 3 diff (working tree vs `HEAD` `a4c2e48`):

- `apps/api/app/smoke/probe.py` (untracked, new)
- `scripts/run_smoke.py` (untracked, new)
- `scripts/run_scheduler.py` (modified)
- `apps/api/tests/test_smoke_probe.py`, `apps/api/tests/test_smoke_runner.py`,
  `apps/api/tests/test_scheduler_heartbeat.py` (untracked, new)
- `infra/docker-compose.yml`, `infra/docker-compose.prod.yml` (modified)
- `infra/docker/api.Dockerfile` (modified)
- `scripts/check_prod_config.py` (modified)

Read for contract verification (read-only): `apps/api/app/core/config.py`,
`apps/api/app/services/alerting.py`, `apps/api/app/api/v1/endpoints/deployments.py`,
`apps/api/app/api/v1/deps.py`, `apps/api/app/api/v1/endpoints/telemetry.py`,
`apps/api/app/repositories/telemetry.py`, `apps/api/app/smoke/registry.py`,
`apps/api/app/main.py`, `apps/api/app/api/v1/endpoints/health.py`.

## EVIDENCE

### Gate results (all run read-only)

| Gate | Command | Result |
|---|---|---|
| Focused smoke tests | `docker compose --env-file .env -f infra/docker-compose.yml run --rm api python -m pytest tests/test_smoke_probe.py tests/test_smoke_runner.py tests/test_scheduler_heartbeat.py -q` | **35 passed** |
| Production config checker | `python3 scripts/check_prod_config.py` | **OK: production compose + image checks passed** (exit 0) |
| Whitespace/conflict markers | `git diff --check` | clean (exit 0) |
| Image build (dev target) | `docker compose --env-file .env -f infra/docker-compose.yml build api` | success |
| Image build (runtime target) | `docker build --target runtime -f infra/docker/api.Dockerfile -t ai-incident-investigator-api:review-runtime .` | success; `/app/scripts` contains `run_scheduler.py`, `run_smoke.py`; `/app/app/smoke/{probe,registry}.py` present; `/app/config/services.yaml` present |
| Runtime import smoke | `python -c "import app.smoke.probe, scripts.run_smoke"` in runtime image | imports ok |
| Prod runner startup | `docker run --rm -e APP_ENV=production -e INGEST_API_KEY=<placeholder> -e SMOKE_API_URL=http://api:8000 ai-incident-investigator-api:latest python -m scripts.run_smoke --once` | **exit 1**, `app.core.config.ProductionConfigError: Production configuration is incomplete or unsafe. Set or fix these environment variables: DATABASE_URL, OPERATOR_API_KEY, LLM_PROVIDER, LLM_MODEL, ALERT_WEBHOOK_URL, ALERT_TELEGRAM_BOT_TOKEN, ALERT_TELEGRAM_CHAT_ID` |
| Prod runner startup (runtime image) | same command against `ai-incident-investigator-api:review-runtime` | same `ProductionConfigError`, same missing-variable list |

### ISSUE 1 — CRITICAL — the runner cannot persist its version state; the whole smoke pipeline is dead in both stacks

**Files/lines**

- `infra/docker-compose.yml:99-115` — local `smoke` service, volume mount
  `smoke_version_state:/var/lib/investigator-smoke` at line 114.
- `infra/docker-compose.prod.yml:137-155` — prod `smoke` service, same mount at line 152.
- `infra/docker/api.Dockerfile:39` (`USER app`, runtime) and `:61` (`USER app`, dev) — both
  stages run as uid 10001. The Dockerfile never creates `/var/lib/investigator-smoke`
  (verified: the path is **absent** in the runtime image), so Docker materializes the
  named-volume mountpoint owned by **root:root** while the container writes as uid 10001.
- `apps/api/app/smoke/probe.py:376-383` — `VersionStore.save()`:
  `self.path.parent.mkdir(parents=True, exist_ok=True)` succeeds against the existing
  root-owned directory, then `temporary.write_text(...)` raises `PermissionError`.
- `scripts/run_smoke.py:235-245` — `handle_version(...)` calls `store.set(...)` **inside**
  the per-check loop, i.e. the write happens *before* `post_metrics(...)` at
  `scripts/run_smoke.py:252-253`.
- `scripts/run_smoke.py:285-286` — `run_forever` catches the exception and only logs
  `smoke: cycle failed (PermissionError)`; the loop continues, and every cycle dies at the
  same place.

**Reproduction (exact, disposable, no pilot URL touched)**

```bash
docker volume create smoke_review_vol2
docker run --rm -v smoke_review_vol2:/var/lib/investigator-smoke \
  --entrypoint python ai-incident-investigator-api:review-runtime -c "
from pathlib import Path
from app.smoke.probe import VersionStore
import os
print('uid', os.getuid())
s = VersionStore(Path('/var/lib/investigator-smoke/versions.json'))
try:
    s.set(type('X',(),{'name':'a','environment':'b'})(), type('Y',(),{'name':'c'})(), '1.0')
    print('STORE OK')
except Exception as e:
    print('STORE FAILED:', type(e).__name__, e)
"
docker volume rm smoke_review_vol2
```

Observed:

```
uid 10001
STORE FAILED: PermissionError [Errno 13] Permission denied: '/var/lib/investigator-smoke/versions.json.tmp'
```

The same run against the dev image (`ai-incident-investigator-api:latest`, uid 10001) gives
the identical `PermissionError`, so the local stack fails the same way.

**Consequence proven by cycle simulation** (real `run_cycle`, `httpx.MockTransport`, no
network):

```python
class BrokenStore(VersionStore):
    def save(self): raise PermissionError("state dir not writable")
run_cycle(client, registry, settings, store, "http://api:8000")
```

Observed:

```
CYCLE ABORTED: PermissionError state dir not writable
requests seen: ['/api/health']
```

The cycle aborts **after** the pilot probe and **before** `post_metrics(...)`. Therefore:

- no `smoke_check_failed` / `smoke_check_duration_ms` / `smoke_runner_heartbeat` metric is
  ever ingested → the Step 4 detection rule can never see data;
- no version is ever stored → the first observation is re-read as "no previous version"
  on every cycle, so the baseline/deployment-change policy cannot work either;
- `run_forever` swallows the error, so the container stays "Up" while doing nothing — a
  silent failure, the worst failure mode for a monitoring component.

**Severity**: CRITICAL. The feature cannot work in either stack as shipped.

**Direction of a fix** (not applied here): the state directory must be created and owned
by the runtime user in the image (e.g. `RUN mkdir -p /var/lib/investigator-smoke && chown
app:app /var/lib/investigator-smoke` before `USER app`, with the same for the dev stage),
and/or the mount must be configured so the container user owns it. Independently, the
write-to-state failure should not abort the cycle: `store.set(...)` failing should be
caught and logged so the metrics for that cycle are still posted.

### ISSUE 2 — CRITICAL — the production `smoke` container cannot start; it demands secrets the runner does not use

**Files/lines**

- `infra/docker-compose.prod.yml:143-147` — prod `smoke` service environment:
  `APP_ENV: production`, `SMOKE_API_URL`, `SMOKE_VERSION_STATE_PATH`, and
  `INGEST_API_KEY: ${INGEST_API_KEY:?...}`. Nothing else.
- `scripts/run_smoke.py:31` (`from app.core.config import Settings, get_settings`) and
  `scripts/run_smoke.py:317` (`settings = get_settings()` inside `main()`).
- `apps/api/app/core/config.py:256-269` — `Settings._enforce_production_safety` raises
  `ProductionConfigError` when `app_env == "production"` and
  `_production_config_problems(...)` (`:88-140`) is non-empty. The problems list covers
  `DATABASE_URL`, `OPERATOR_API_KEY`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, and the
  alert destinations — none of which the runner touches.

**Reproduction**

```bash
docker run --rm -e APP_ENV=production -e INGEST_API_KEY=<placeholder> \
  -e SMOKE_API_URL=http://api:8000 ai-incident-investigator-api:latest \
  python -m scripts.run_smoke --once
```

Observed: exit **1**, `ProductionConfigError` naming `DATABASE_URL, OPERATOR_API_KEY,
LLM_PROVIDER, LLM_MODEL, ALERT_WEBHOOK_URL, ALERT_TELEGRAM_BOT_TOKEN,
ALERT_TELEGRAM_CHAT_ID`. The same failure occurs with the `runtime`-target image, so it is
not a dev-only artifact. With `restart: unless-stopped` (`docker-compose.prod.yml:153`)
this is a permanent crash loop in production.

Note the same class of problem was already solved for the scheduler: `scripts/run_scheduler.py`
never constructs `Settings` (it builds a `SimpleNamespace` at `:125-136`), so the prod
`scheduler` service starts fine with only `OPERATOR_API_KEY`. The smoke runner did not
receive that treatment.

**Severity**: CRITICAL. Production smoke monitoring never runs.

**Direction of a fix** (not applied here): do **not** widen the prod `smoke` service with
`DATABASE_URL`, `LLM_*` or alert credentials — that would grant a probe-only container
secrets it has no use for (and `LLM_API_KEY` would be a real credential leak to a
component that only speaks the ingest API). The narrower fix is to make the runner read
its own settings without the whole-application production gate: e.g. resolve
`smoke_retries`, `smoke_retry_delay_seconds`, `smoke_registry_path` and `ingest_api_key`
from `Settings` while avoiding the app-wide production validator (a dedicated
`SmokeSettings`/subset construction, or the same `SimpleNamespace` approach the scheduler
already uses).

### ISSUE 3 — MEDIUM — heartbeat liveness is only proven for *due* services; a runner with an empty/unschedulable registry reports "missing"

**Files/lines**

- `scripts/run_smoke.py:225-250` — `heartbeat_point(...)` is appended **inside** the
  per-service loop, i.e. only for services that were probed in this cycle.
- `scripts/run_smoke.py:248-250` — `points.append(heartbeat_point(...))`.
- `scripts/run_smoke.py:252-253` — `post_metrics(...)` is called with those points only.
- `scripts/run_scheduler.py:45-93` — `HeartbeatMonitor.check()` queries
  `GET /api/v1/telemetry/metrics?metric_name=smoke_runner_heartbeat&limit=1` and treats an
  empty `items` list as `"missing"` → Telegram alert.

Because the heartbeat is per-service and only for due services, a cycle in which no
service is due produces **no heartbeat point at all**. The monitor's newest-point query
(`apps/api/app/repositories/telemetry.py:176-183` orders `recorded_at DESC, id DESC`, so
`limit=1` is the newest) hides that for the shipped registry (two `critical` services at
60 s and one `standard` at 300 s, `apps/api/app/smoke/registry.py:189-202`), but the
contract "the runner emits a heartbeat every cycle" is not what the code does. It also
means the heartbeat cannot distinguish "runner alive" from "runner alive but nothing was
due", and it couples liveness to the tier schedule rather than to the runner loop.

**Direction of a fix** (not applied here): emit one runner-level heartbeat per cycle
(independent of the per-service probes), or make the monitor query for "any heartbeat
within the stale window" rather than "the newest heartbeat exists".

### ISSUE 4 — MEDIUM — the heartbeat monitor can fire a false alert at first start and re-arm on every flap

**Files/lines**: `scripts/run_scheduler.py:55-91`.

- On the very first check after deployment, if the smoke runner has not yet posted a
  heartbeat, `items` is empty → reason `"missing"` → a Telegram "probes may have stopped"
  alert is sent. The `alerted` flag (`:47`, `:72-73`, `:91`) suppresses repeats but is
  cleared on the first `"healthy"` reading (`:69-71`), so a runner that flaps
  healthy→missing→healthy produces a fresh alert on every flap. There is no time-based
  cooldown, only a state-transition latch.
- The `alerted` latch is set **after** `send_telegram` (`:84-91`); `alerting.send_telegram`
  is best-effort and returns `False` when unconfigured
  (`apps/api/app/services/alerting.py:41-59`), so an unconfigured-but-"missing" state
  still flips the latch to `alerted` and is then silent.

**Direction of a fix** (not applied here): treat "missing" as alert-worthy only after a
grace period (or only after the first successful cycle has ever been observed), and add a
time-based cooldown on re-alert.

### ISSUE 5 — LOW — the scheduler reads a threshold from a duplicate, ad-hoc settings source instead of `Settings`

**Files/lines**: `scripts/run_scheduler.py:125-136` builds a `SimpleNamespace` with
`smoke_heartbeat_stale_seconds` read from `SMOKE_HEARTBEAT_STALE_SECONDS`
(default `900`), while `apps/api/app/core/config.py:254` already defines
`smoke_heartbeat_stale_seconds: int = Field(default=900, gt=0)`. Two sources, no
cross-check, and the prod `scheduler` service (`infra/docker-compose.prod.yml:163-170`)
does not set the variable, so the value silently comes from the hardcoded default rather
than from `Settings`. The same `SimpleNamespace` pattern is, however, the correct precedent
for fixing ISSUE 2.

### ISSUE 6 — LOW — `httpx.InvalidURL` escapes the probe's closed failure-reason set and aborts the cycle

**Files/lines**: `apps/api/app/smoke/probe.py:169-208` catches `httpx.TimeoutException`,
`httpx.TransportError` and `httpx.RequestError`. `httpx.InvalidURL` is **not** a
`RequestError` subclass, so a malformed URL escapes `probe_check` entirely, propagates
through `scripts/run_smoke.py:234` → `run_cycle` → `run_forever`'s catch-all
(`scripts/run_smoke.py:285-286`) and kills the whole cycle (no metrics, no heartbeat) —
the same silent-failure shape as ISSUE 1. The registry's URL validation
(`apps/api/app/smoke/registry.py:98-119`) makes a truly invalid URL unlikely, so this is
defence in depth rather than an observed break.

### Verified as correct (no action)

- **Probe classifications** (`apps/api/app/smoke/probe.py`): timeout / connect_error /
  bad_status / assertion_failed / bad_redirect, with `bad_redirect` decided **before** the
  generic status mismatch (`:246-254`); failure reasons are a closed set (`:41-47`).
- **Retries**: initial attempt + `retries` retries, retry sleep only between attempts
  (`:160-218`), a passing attempt returns immediately (`:214-215`).
- **Metrics contract**: `smoke_check_failed` = 1 fail / 0 pass, unit `boolean`, labels
  `{check, status_code, duration_ms, reason}` (`probe.py:71-79`, `:282-313`);
  `smoke_check_duration_ms` unit `ms`; `smoke_runner_heartbeat` unit `boolean`
  (`:316-329`).
- **Version policy** (`scripts/run_smoke.py:155-200`): first observation = baseline, no
  deployment; a change posts a deployment with metadata
  `{source: smoke-runner, previous_version}` and timezone-aware `deployed_at`
  (`:110-121`); a **failed** deployment post leaves the stored version untouched so the
  next cycle retries it (`:185-196`); a successful change stores the new version and
  re-probes immediately (`:197-200`).
- **Atomic state write**: temp file + `Path.replace()` (`probe.py:376-383`) — atomic on
  the same filesystem; correct pattern, only the ownership is broken (ISSUE 1).
- **Secret hygiene**: no header or credential is ever logged; failures log only
  `type(exc).__name__` / HTTP status (`scripts/run_smoke.py:88,92,129,134,286`);
  `ingest_headers` adds `X-Ingest-Key` only when configured (`:61-67`). Secret sweep over
  both commits and the diff found no hardcoded credential.
- **Deployment POST auth**: `POST /api/v1/deployments` is guarded by
  `enforce_ingest_auth` (`apps/api/app/api/v1/endpoints/deployments.py:37`), so the
  runner's `X-Ingest-Key` header is the correct and sufficient credential — the dispatch
  text about an operator key for that endpoint does not match the code.
- **Existing detection POST unchanged** (`scripts/run_scheduler.py:96-117`): same URL,
  same `{"window_seconds": WINDOW}` body, same `X-Operator-Key` header handling; the
  heartbeat check is additive and wrapped in its own try/except (`:92-93`), so it cannot
  break the detection loop.
- **Compose wiring**: local `api` gained a healthcheck (needed by `depends_on:
  service_healthy` for `smoke`); prod `api` already had one; the `smoke` service depends
  on `api: service_healthy` in both stacks; prod `smoke` has `restart: unless-stopped`
  (`:153`), local `smoke` has no restart policy (`docker-compose.yml:99-115`) — a local
  crash therefore stays down; `smoke_version_state` volume is declared in both files
  (`docker-compose.yml:142`, `docker-compose.prod.yml:218`).
- **Production checker** (`scripts/check_prod_config.py:103-110, 282-329`): exact service
  set `db/migrate/api/scheduler/smoke/web`, dev assets (`tests`, `eval`, `scenarios`,
  `packages`) still banned from the runtime stage, non-root `USER` still required, and
  exactly `scripts/{run_scheduler.py, run_smoke.py, __init__.py}` allowed — it ran green
  and still rejects dev assets. It does **not** catch ISSUE 1 (image does not create the
  state dir) or ISSUE 2 (prod `smoke` env is not production-safe for `Settings`).
- **Worker tests are not vacuous**: 35 tests pass; the HTTP surface is exercised through
  `httpx.MockTransport` (`test_smoke_probe.py:69-75`, `test_smoke_runner.py:120-136`),
  the version-policy cases assert on real recorded request bodies and on the persisted
  store state (`test_smoke_runner.py:224-336, 369-438`), and the heartbeat tests assert
  the exact query string and the exact alert text
  (`test_scheduler_heartbeat.py:47-53`). No source-text assertions, no mock asserting
  its own behavior.

## COVERAGE LIMITS

Not reviewed / not verified in this pass (out of scope or blocked by the constraints):

- **Step 4 detection rule** (`smoke_check_failed` → incident) is out of scope; this
  review only establishes that the metrics ISSUE 1/2 prevent it from ever receiving data.
- **No live pilot HTTP** was performed (forbidden): the pilot URLs in
  `config/services.yaml` (`office.naviku.com`, `kicauai.com`, `contentflow.naviku.com`)
  were never contacted, so real response shapes, TLS behaviour and the
  `/api/health/ready` TODO in the registry were not exercised.
- **No shared/prod DB** was touched; `alembic downgrade/upgrade` was refused by the
  sandbox policy, so migration-chain effects of the new metric/label shapes were not
  re-verified here (the pre-existing 0001-0005 chain was confirmed by inspection).
- **Full backend suite** was not run (budget); only the three focused smoke test files
  (35 tests) plus the production config checker. `make test-api` / `make test-eval` /
  web tests remain unrun for this diff.
- **Prod compose `config -q`** was not executed with production-shaped secrets (no
  credential values were read or synthesised); the checker script was run instead, and it
  does not exercise `docker compose config`.
- **Telegram delivery** was not exercised (no outbound message sent); only the call
  sites and the best-effort contract in `apps/api/app/services/alerting.py` were read.
- **Coolify / nginx / external-network deployment** was not exercised; the prod
  `smoke` service joins only the `default` network, so its reachability to `api`
  (which also joins `investigator`) was verified by compose inspection, not by a running
  stack.
- **Pre-existing unrelated working-tree changes** were deliberately ignored per scope:
  `.loop/state.md`, `eval/results/latest.json`, `eval/tests/test_log_forwarder.py`,
  `packages/investigator-client-py/`, `packages/investigator-client-ts/`,
  `scripts/alert_collector.py`, `scripts/log_forwarder.py`. They are not part of the
  Step 3 diff and were not evaluated.
- **Concurrency**: `run_cycle` is single-threaded per process; two runners sharing one
  state file were not tested (the atomic temp-file+replace pattern is safe for a single
  writer only).
- **Long-interval behaviour**: the 300 s `standard` tier versus the 300 s scheduler
  interval and the 900 s stale threshold were analysed by inspection only; no
  time-accelerated integration run was performed.

## Summary

Two decisive defects, both reproduced against the built images:

1. the runtime/dev containers run as uid 10001 while the named-volume state directory is
   root-owned → `VersionStore.save()` raises `PermissionError` → the cycle aborts after
   the probe and before any metric is posted, so nothing the runner does reaches the
   database (silent failure, container stays "Up");
2. the production `smoke` service sets `APP_ENV=production` but supplies only
   `INGEST_API_KEY`, so `get_settings()` raises `ProductionConfigError` and the
   production runner crash-loops on start — without adding unused DB/LLM/alert secrets to
   that container.

Verification of the rest of the Step 3 acceptance surface (probe classification, retry and
assertion semantics, metric labels/units, secret-safe logs, version baseline/change/
retry/immediate-reprobe policy, atomic state replacement, unchanged detection POST, exact
production script/service allow-list, non-vacuous worker tests) came out clean.
