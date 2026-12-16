VERDICT: PASS

# SMOKE-3-REREVIEW — verification of every prior FAIL issue

Independent re-review of the Step 3 diff after the SMOKE-3C / 3D / 3E fix slices.
Read-only: no source/test/config edit, no git mutation, no deploy/push, no live pilot
HTTP, no shared/prod DB, no secret read or printed. Only this artifact was written.

## SKILLS LOADED

| Skill | Source | Status |
|---|---|---|
| `requesting-code-review` | Hermes Brain MCP `hermes_skill_get` → `software-development/requesting-code-review/SKILL.md` (v2.1.1) | loaded (full body, re-loaded this turn) |
| `database-backed-feature-development` | Hermes Brain MCP (loaded in the prior review turn of this session) | carried over; not re-fetched (no context loss) |
| `security-audit` | Hermes Brain MCP (loaded in the prior review turn of this session) | carried over; not re-fetched (no context loss) |

Worker artifacts read as self-reports only (`SMOKE-3C-FIX.result.md`,
`SMOKE-3D-FIX.result.md`, `SMOKE-3E-FIX.result.md`); every claim below was re-verified
independently against the current tree and the built images.

## PRIOR ISSUES — VERIFICATION

### ISSUE 1 (CRITICAL) — state directory not writable by the runtime user → **FIXED, verified**

**Root cause fixed**: `infra/docker/api.Dockerfile:36` now runs
`RUN install -d -o app -g app /var/lib/investigator-smoke && chown -R app:app /app`
before `USER app`, so the mountpoint exists in the image owned by uid 10001 and Docker
seeds a fresh named volume from it with that ownership.

**Empirical proof (current runtime image, built from the current tree):**

```
$ docker build --target runtime -f infra/docker/api.Dockerfile \
    -t ai-incident-investigator-smoke-rereview-runtime .
# ... DONE

$ docker run --rm --entrypoint sh ai-incident-investigator-smoke-rereview-runtime \
    -c 'stat -c "%u:%g %a %n" /var/lib/investigator-smoke; id'
10001:10001 755 /var/lib/investigator-smoke
uid=10001(app) gid=10001(app) groups=10001(app)
```

Two-container write/read on one fresh disposable named volume (container 1 writes, is
removed, container 2 reads the same value back):

```
$ docker volume create smoke_rereview_vol
$ docker run --rm -v smoke_rereview_vol:/var/lib/investigator-smoke --entrypoint python \
    ai-incident-investigator-smoke-rereview-runtime -c "<VersionStore.set + get>"
{"uid": 10001, "value": "v1"}
$ docker run --rm -v smoke_rereview_vol:/var/lib/investigator-smoke --entrypoint python \
    ai-incident-investigator-smoke-rereview-runtime -c "<VersionStore.get>"
{"uid": 10001, "value": "v1"}
$ docker volume rm smoke_rereview_vol
```

**The worker's real-container regression test passes against the current runtime image:**

```
$ SMOKE_RUNTIME_TEST_IMAGE=ai-incident-investigator-smoke-rereview-runtime \
    python -m pytest apps/api/tests/test_smoke_state_volume.py -q --noconftest
.                                                                        [100%]
1 passed in 3.75s
```

The test (`apps/api/tests/test_smoke_state_volume.py:29-77`) mounts a disposable named
volume, writes through the real `VersionStore` as the image user, then reads the same
value from a second container, and asserts `first == second == {"uid": 10001,
"value": "v1"}`; it removes the volume in a `finally` block. It skips when
`SMOKE_RUNTIME_TEST_IMAGE` is unset, so the ordinary backend suite needs no Docker.

**The dev (default-target) image is fixed too** — the local stack builds that target:

```
$ docker run --rm --entrypoint sh ai-incident-investigator-api:latest \
    -c 'stat -c "%u:%g %a %n" /var/lib/investigator-smoke'
10001:10001 755 /var/lib/investigator-smoke
$ docker run --rm -v smoke_rr_dev:/var/lib/investigator-smoke --entrypoint python \
    ai-incident-investigator-api:latest -c "<write>"
DEV IMAGE WRITE OK uid 10001
```

**Also verified**: the production checker now pins this contract —
`scripts/check_prod_config.py:301-312` requires the runtime stage to create
`/var/lib/investigator-smoke` owned by `app`; `python3 scripts/check_prod_config.py`
→ `OK: production compose + image checks passed` (exit 0).

**Status: RESOLVED.**

### ISSUE 2 (CRITICAL) — production runner demanded unrelated credentials → **FIXED, verified**

**Fix**: `scripts/run_smoke.py:58-103` introduces `SmokeRunnerSettings` (a
`pydantic_settings.BaseSettings` with only the runner's own boundary fields, each
default read from `Settings.model_fields[...].default`) and `load_smoke_settings()`;
`main()` now calls `load_smoke_settings()` (`scripts/run_smoke.py:373`) instead of
`get_settings()`. The application-wide production validator never runs for the runner,
and no DB / operator / LLM / alert credential is added to the container — the
least-privilege direction the review required.

**Empirical proof (current runtime image, `APP_ENV=production`, ingest key only,
synthetic local registry and endpoint, no pilot contacted):**

```
$ docker run --rm -v /tmp/smoke_rr_reg:/reg:ro -v /tmp/smoke_rr_state:/state \
    -e APP_ENV=production -e INGEST_API_KEY=placeholder-value \
    -e SMOKE_API_URL=http://127.0.0.1:9 \
    ai-incident-investigator-smoke-rereview-runtime \
    python -m scripts.run_smoke --once --registry /reg/services.yaml \
        --state /state/versions.json
smoke: metric ingest failed (ConnectError)
EXIT=0
```

No `ProductionConfigError`, no `DATABASE_URL` / `OPERATOR_API_KEY` / `LLM_*` /
`ALERT_*` demanded, exit 0, and the only failure logged is the redacted exception class
against a deliberately unreachable local endpoint — **no pilot URL was contacted**.

**Status: RESOLVED.**

### ISSUE 3 (MEDIUM) — heartbeat only for due services → **FIXED, verified**

`scripts/run_smoke.py:277-283` builds the heartbeat points for **every registry
service, every cycle, before the due filter**; the due filter now only gates the probes
(`:285-291`), and the cycle docstring states the contract (`:269-271`).

**Empirical proof** (real `run_cycle`, `httpx.MockTransport`, no network): first cycle
probes and posts both metric families; a second cycle with nothing due posts **only**
the heartbeat:

```
second-cycle requests: ['/api/v1/telemetry/metrics']
metric names: ['smoke_runner_heartbeat']
```

Per-cycle composition with a 2-service registry (one critical, one standard):

```
points in one cycle: 6
heartbeat points: 2
check-metric points: 4
runner sleep seconds between cycles: 5.0
```

Heartbeat is therefore decoupled from the tier schedule, and the monitor's
"newest heartbeat" query (`recorded_at DESC, id DESC` in
`apps/api/app/repositories/telemetry.py:176-183`) keeps working.

**Status: RESOLVED.**

### ISSUE 4 (MEDIUM) — false alert at first start / flap re-arm → **FIXED, verified**

`scripts/run_scheduler.py:68` records `created_at`; `:99-102` applies a start-up grace
that suppresses **only** the `missing` case until the stale threshold has elapsed since
monitor creation (`_grace_elapsed`, `:124-128`). A heartbeat that exists but is old
(`stale`) still alerts immediately (`:88-93`). The one-alert-per-transition latch
(`:97-98`, `:120`) and the recovery re-arm (`:94-96`) are intact.

**Empirical proof** (real `HeartbeatMonitor`, monkeypatched transport, real
`send_telegram` replaced by a recorder):

```
grace missing alerts: 0                      # missing inside the grace -> silent
after stale alerts: 1                        # stale -> immediate alert
after repeats alerts: 1                      # latch holds
after healthy alerts: 1 alerted flag: False  # healthy -> rearm
after rearm+missing alerts: 2                # a later missing alerts again
```

**Status: RESOLVED.**

### ISSUE 5 (LOW) — duplicated heartbeat-stale default → **FIXED, verified**

`scripts/run_scheduler.py:33-46` adds `heartbeat_stale_seconds()`: the environment
variable `SMOKE_HEARTBEAT_STALE_SECONDS` wins, otherwise the value comes from
`Settings.model_fields["smoke_heartbeat_stale_seconds"].default` — the field default
is read, **no `Settings` instance is constructed**, so the production validator cannot
be triggered by the scheduler.

**Empirical proof:**

```
ISSUE5 fallback: 900 settings field default: 900
ISSUE5 env override: 123
```

**Status: RESOLVED.**

### ISSUE 6 (LOW) — `httpx.InvalidURL` escaped the closed reason set → **FIXED, verified**

`apps/api/app/smoke/probe.py:193` now catches `(httpx.RequestError, httpx.InvalidURL)` and
classifies it as `connect_error` (`:206`), so a malformed URL can no longer abort a
cycle.

**Empirical proof** (real `probe_check` against a service whose `base_url` contains a
space, i.e. an invalid URL):

```
ISSUE6 reason: connect_error == connect_error: True
```

**Status: RESOLVED.**

## GATES RE-RUN (current tree)

| Gate | Command | Result |
|---|---|---|
| Combined Step 3 tests | `docker compose --env-file .env -f infra/docker-compose.yml run --rm api python -m pytest tests/test_smoke_probe.py tests/test_smoke_runner.py tests/test_scheduler_heartbeat.py tests/test_smoke_state_volume.py -q` | **44 passed, 1 skipped** (the volume test skips without `SMOKE_RUNTIME_TEST_IMAGE`; run separately → 1 passed) |
| Volume regression (real containers) | `SMOKE_RUNTIME_TEST_IMAGE=ai-incident-investigator-smoke-rereview-runtime python -m pytest apps/api/tests/test_smoke_state_volume.py -q --noconftest` | **1 passed** |
| Full backend suite | `docker compose --env-file .env -f infra/docker-compose.yml run --rm api python -m pytest -q` | **228 passed, 1 skipped, 1 warning** (the Starlette `httpx2` deprecation warning, pre-existing) |
| Production config checker | `python3 scripts/check_prod_config.py` | **OK: production compose + image checks passed** (exit 0) |
| Local compose config | `docker compose --env-file .env.example -f infra/docker-compose.yml config -q` | exit 0 |
| Prod compose config (safe placeholders only) | `env POSTGRES_DB=… DATABASE_URL=… LLM_PROVIDER=openai_compatible LLM_MODEL=m LLM_API_KEY=k INGEST_API_KEY=ik OPERATOR_API_KEY=ok ALERT_TELEGRAM_BOT_TOKEN=t ALERT_TELEGRAM_CHAT_ID=c DASHBOARD_BASIC_AUTH_USER=u DASHBOARD_BASIC_AUTH_PASSWORD=p docker compose -f infra/docker-compose.prod.yml config -q` | exit 0 |
| Diff hygiene | `git diff --check` | clean (exit 0) |
| Secret sweep on the diff | `git diff \| grep "^+" \| grep -inE "(api_key\|secret\|password\|token\|passwd)\s*=\s*['\"][^'\"]{6,}['\"]"` | no match (exit 1) |
| Runtime image build | `docker build --target runtime -f infra/docker/api.Dockerfile -t ai-incident-investigator-smoke-rereview-runtime .` | success |
| Runtime image contents | `ls /app` → `scripts/run_smoke.py`, `scripts/run_scheduler.py`, `app/smoke/{probe,registry}.py`, `config/services.yaml`; **no `/app/.env`** | as expected |
| Runtime imports | `import app.smoke.probe, scripts.run_smoke` in the runtime image | imports ok |
| Prod scheduler startup (runtime image, `APP_ENV=production`, operator key only, no DB/LLM/alert creds) | `python -m scripts.run_scheduler` | started cleanly: `scheduler: POST http://127.0.0.1:9/api/v1/detection/run every 300s`, then only redacted best-effort failures (`detection failed: <urlopen error …>`, `heartbeat check failed: <urlopen error …>`); container stopped afterwards |

## NEW ISSUES FOUND IN THIS RE-REVIEW

None blocking. Observations only, with the evidence that produced them:

- **LOW — heartbeat volume grows with the loop, not with the tier interval.**
  `scripts/run_smoke.py:54` keeps `DEFAULT_SLEEP_SECONDS = 5.0` and the heartbeat is now
  emitted for every service on **every** cycle (`:277-283`). Measured: 2 services → 2
  heartbeat points per 5 s cycle. At the shipped 3-service registry that is ~3 points /
  5 s ≈ 50 k heartbeat rows/day in `metric_points`, versus ~1 per service per tier
  interval before. Functionally correct (the monitor reads the newest point) and the
  detection rule keys on `smoke_check_failed`, not the heartbeat, but it is an
  operational cost the operator should know about. Not a correctness defect and not
  covered by the reviewed acceptance list; a longer cycle sleep or a single
  runner-level heartbeat would reduce it.
- **INFO — local compose `smoke` has no restart policy** (`infra/docker-compose.yml:99-115`),
  while the prod service has `restart: unless-stopped` (`docker-compose.prod.yml:153`).
  Local-only; a local crash stays down until `docker compose up` again. Left as-is by
  the fix slices and out of the reviewed acceptance list.
- **INFO — the prod `smoke` service joins only the `default` network**
  (`docker-compose.prod.yml:154-155`) while the prod `api` is on `default` +
  `investigator`; the runner only needs `http://api:8000`, which is reachable. Correct
  as configured.

No new security-relevant logic was introduced by the fixes: the new
`SmokeRunnerSettings` reads only `smoke_*` plus `ingest_api_key` and never logs it
(`scripts/run_smoke.py:110-117` sends it only as a header when configured); the
scheduler's `heartbeat_stale_seconds()` reads the `Settings` **field default** without
constructing `Settings`, so it cannot drag the production validator in; the heartbeat
monitor's exception path still logs only the exception message of a best-effort
network call (`scripts/run_scheduler.py:121-122`) and never a credential.

## COVERAGE LIMITS

- **No live pilot HTTP** was performed (forbidden): `config/services.yaml` pilot
  endpoints (`office.naviku.com`, `kicauai.com`, `contentflow.naviku.com`) were never
  contacted. All probe-level verification used `httpx.MockTransport` or a deliberately
  unreachable local endpoint (`127.0.0.1:9`).
- **No shared/prod DB** was touched; no migration was run or reverted. The 0001–0005
  chain was confirmed by inspection only.
- **The web/OpenAPI layers** are untouched by this diff and were not re-reviewed;
  `packages/contracts/openapi/openapi.json` and `apps/web/src/types/api.ts` carry no
  smoke-specific change (verified by grep: no `smoke` occurrences).
- **Compose was validated by `config -q`** with placeholder values only; no stack was
  started in prod mode, no Coolify/nginx path exercised, and the prod external
  network (`investigator-internal`) reachability was verified by compose inspection
  only.
- **The real-container volume regression was executed on the host** with a disposable
  pytest environment and the host Docker CLI/socket, because the API container ships
  neither a Docker CLI nor the socket (`NO_DOCKER_CLI`, no `/var/run/docker.sock`).
  The image under test is the current `runtime`-target build; the test file itself is
  unchanged by this re-review. The host-side pytest environment was created from the
  local package cache only — an environment/setup step, **not** a product defect and
  not a finding against the code.
- **Pre-existing unrelated working-tree changes** were ignored per scope:
  `.loop/state.md`, `eval/results/latest.json`, `eval/tests/test_log_forwarder.py`,
  `packages/investigator-client-py/`, `packages/investigator-client-ts/`,
  `scripts/alert_collector.py`, `scripts/log_forwarder.py`.
- **Not re-verified** (already clean in the prior review, no need to repeat): probe
  classification/retries/assertion semantics, metric labels and units, secret-safe
  logging, the version baseline/change/retry/immediate-reprobe policy, atomic temp-file
  replacement, and the unchanged detection POST — all still visible in the current
  source at the same locations, and the 44-test combined suite plus the 228-test full
  suite pass.
- **Concurrency** of two runners sharing one state file remains untested (single-writer
  assumption unchanged).

## Summary

All six prior issues are empirically resolved against the current tree and freshly built
images: the state directory is created `app`-owned in both image stages and survives
across two containers on one named volume (uid 10001, value `v1` written then read
back); the production runner starts with only `APP_ENV=production` and an ingest key,
demanding no database, operator, LLM or alert credential; the heartbeat is emitted every
cycle regardless of what is due; the start-up grace covers only the `missing` case while
a stale point alerts immediately, with the latch and rearm intact; the stale threshold
has a single source of truth read without constructing `Settings`; and an invalid URL is
classified `connect_error`. The combined Step 3 suite (44 passed, 1 skipped), the
real-container volume regression (1 passed), the full backend suite (228 passed, 1
skipped), the production config checker, both compose config validations, the runtime
image build/import/startup checks and `git diff --check` are all green, with no new
security-relevant or blocking logic introduced.
