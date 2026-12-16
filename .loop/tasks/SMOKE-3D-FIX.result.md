STATUS: done

# SMOKE-3D — production startup + heartbeat semantics + InvalidURL

Fixes review issues **2**, **3**, **4**, **6** from
`.loop/tasks/SMOKE-3-REVIEW.review.md`. Issues 1 and 5 were out of scope.
No compose/Docker/config edit, no git action, no deploy, no live pilot URL.

## SKILLS LOADED

- `test-driven-development` — Hermes Brain MCP `hermes_skill_get(name="test-driven-development")`, loaded in full (v1.1.0) earlier in this session. Applied: one failing test per behaviour, RED verified before the implementation, fix the code and never the assertion, a test that cannot fail is not a test.
- `security-audit` — loaded earlier in this session. Applied: the runner must not be *given* secrets it has no use for (that is a credential-exposure finding, not a convenience), and failure logs stay redacted (status / exception class only).

## FILES CHANGED

| File | Change |
|---|---|
| `scripts/run_smoke.py` | (1) New `SmokeRunnerSettings` + `load_smoke_settings()`: the runner reads only its own boundary config and no longer builds the application-wide `Settings`, so the app-wide production gate no longer applies to it. (2) The heartbeat is now emitted for every registry service on **every** cycle, before the due filter. (3) Type hints widened to `RunnerSettings`. |
| `apps/api/app/smoke/probe.py` | `httpx.InvalidURL` joins the `httpx.RequestError` branch, so a malformed URL is classified `connect_error` instead of escaping the probe. |
| `scripts/run_scheduler.py` | `HeartbeatMonitor` records `created_at` and applies a start-up grace: a *missing* heartbeat only alerts after the stale threshold has elapsed since monitor creation. A *stale* heartbeat (a recorded but old point) still alerts immediately. The one-alert-per-transition latch and the recovery rearm are unchanged. |
| `apps/api/tests/test_smoke_runner.py` | 3 new tests (production startup, env-driven runner settings, heartbeat with nothing due). |
| `apps/api/tests/test_smoke_probe.py` | 1 new test (`httpx.InvalidURL` → `connect_error`). |
| `apps/api/tests/test_scheduler_heartbeat.py` | 2 new tests (start-up grace, stale alerts without grace); the two pre-existing heartbeat tests now use an explicit clock so they exercise the post-grace path deliberately. |
| `.loop/tasks/SMOKE-3D-FIX.result.md` | This artifact. |

No other file was touched by this task. (`infra/docker/*`, `infra/docker-compose*`,
`scripts/check_prod_config.py`, `apps/api/tests/test_smoke_state_volume.py`
were already modified in the working tree by earlier workers — this task did
not touch them.)

## RED EVIDENCE

**RED 1 — the runner had no production-safe settings loader.**

```
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_probe.py tests/test_smoke_runner.py \
           tests/test_scheduler_heartbeat.py -q
ERROR collecting tests/test_smoke_runner.py
E   ImportError: cannot import name 'load_smoke_settings' from 'scripts.run_smoke'
2 errors, 38 passed
```

**RED 2 — issue 2 reproduced against the built image (before the fix).**

```
$ docker compose -f infra/docker-compose.yml run --rm --no-deps \
    -e APP_ENV=production -e INGEST_API_KEY=placeholder-value \
    -e SMOKE_API_URL=http://api:8000 \
    api python -m scripts.run_smoke --once
app.core.config.ProductionConfigError: Production configuration is incomplete
or unsafe. Set or fix these environment variables: DATABASE_URL,
OPERATOR_API_KEY, LLM_PROVIDER, LLM_MODEL, ALERT_WEBHOOK_URL,
ALERT_TELEGRAM_BOT_TOKEN, ALERT_TELEGRAM_CHAT_ID
exit 1
```

The runner demanded a database URL, an operator key, LLM credentials and both
alert destinations — none of which it uses. The fix removes the demand instead
of adding the secrets to the container.

**RED 3 — issue 3 and issue 4 (expected failures of the new tests).** Before
the implementation, `test_run_cycle_posts_a_heartbeat_even_when_no_service_is_due`
failed (no heartbeat point was posted when nothing was due) and
`test_missing_heartbeat_does_not_alert_during_the_startup_grace` failed (the
monitor alerted immediately on a missing heartbeat).

**RED 4 — issue 6.** `test_invalid_url_is_classified_as_connect_error` failed:
`httpx.InvalidURL` is not a `RequestError` subclass, so it escaped
`probe_check` entirely and would have aborted the whole cycle.

## GREEN EVIDENCE

Focused, all three Step 3 test files together:

```
$ docker compose -f infra/docker-compose.yml build api
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_probe.py tests/test_smoke_runner.py \
           tests/test_scheduler_heartbeat.py -q
41 passed, 1 warning in 4.10s
```

Full backend suite — no regression:

```
$ docker compose -f infra/docker-compose.yml run --rm api pytest -q
225 passed, 1 skipped, 1 warning in 69.79s (0:01:09)
```

## PRODUCTION STARTUP PROOF (issue 2)

Same command the review used to reproduce the crash, against the rebuilt
image, with **only** the runner's own boundary configuration present:

```
$ docker compose -f infra/docker-compose.yml run --rm --no-deps \
    -e APP_ENV=production \
    -e INGEST_API_KEY=placeholder-value \
    -e SMOKE_API_URL=http://api:8000 \
    api python -m scripts.run_smoke --once
smoke: metric ingest failed (ConnectError)
exit 0
```

- No `ProductionConfigError`. The container starts under `APP_ENV=production`
  with `DATABASE_URL`, `OPERATOR_API_KEY`, `LLM_*` and the alert destinations
  **absent** — they are not demanded and not needed.
- `ConnectError` is the expected outcome of `--once` with no API container
  listening; the runner logged it redacted and exited 0 instead of crashing.
- A second run with a throwaway local registry
  (`base_url: http://127.0.0.1:1`, so **no pilot URL is contacted**) and an
  explicit `--state` path produced the same clean start.
- The new test `test_runner_settings_load_in_production_without_unrelated_secrets`
  pins this in the suite: with `APP_ENV=production` and every unrelated
  variable deleted, `load_smoke_settings()` returns the registry path, the
  retry settings, the tier intervals and the ingest key.

## NOTES

- **The runner's configuration source.** `SmokeRunnerSettings` is a separate
  `BaseSettings` with exactly six fields: `smoke_registry_path`,
  `smoke_retries`, `smoke_retry_delay_seconds`,
  `smoke_critical_interval_seconds`, `smoke_standard_interval_seconds` and
  `ingest_api_key`. Every default is read from the application `Settings`
  field definitions (`Settings.model_fields[...].default`), so there is still
  exactly one source of truth for each number — no policy constant was
  duplicated. The environment variable names are the same ones the
  application uses (`SMOKE_RETRIES`, `SMOKE_REGISTRY_PATH`,
  `SMOKE_CRITICAL_INTERVAL_SECONDS`, `INGEST_API_KEY`, …), so the compose
  wiring needs no change. The `app_env` field is deliberately absent: the
  runner has no database, no LLM and no alert channel to misconfigure.
- **Heartbeat semantics (issue 3).** `run_cycle` now builds the heartbeat
  points for *every* registry service first, then applies the due filter for
  the probes. A cycle in which nothing is due posts the heartbeat points and
  no check metrics — pinned by
  `test_run_cycle_posts_a_heartbeat_even_when_no_service_is_due`. The
  scheduler's query (`metric_name=smoke_runner_heartbeat&limit=1`) is
  unchanged and now always finds a point, because the registry guarantees at
  least one service.
- **Start-up grace (issue 4).** `HeartbeatMonitor.created_at` is captured at
  construction. A missing heartbeat alerts only once
  `(now - created_at) > smoke_heartbeat_stale_seconds`; a stale heartbeat (a
  recorded point that is too old) alerts immediately, because it is proof the
  runner stopped rather than proof that it never started. The one-alert-per-
  transition latch and the healthy→rearm behaviour are untouched, and no
  extra cooldown was added.
- **`httpx.InvalidURL` (issue 6).** It is now caught together with
  `httpx.RequestError` and mapped to `connect_error`, so malformed boundary
  data cannot abort a cycle. The failure-reason set is unchanged.
- **Preserved behaviour.** The detection POST in `run_scheduler.py` is
  untouched (same URL, body, header handling and timeout), pinned by the
  pre-existing `test_detection_post_behavior_is_unchanged`. Secret-safe logs
  are unchanged: only the exception class name or the HTTP status is printed,
  and `X-Ingest-Key` is still sent only when configured. The version policy
  (baseline, change, failed-post retry, immediate re-probe) is unchanged.
- **Still open, out of this scope.** Issue 1 (the runtime user cannot write
  the root-owned state directory) and issue 5 (the scheduler reads
  `smoke_heartbeat_stale_seconds` from a duplicate ad-hoc source rather than
  from `Settings`) were explicitly not part of this slice.
- No compose, Dockerfile, config, or registry file was edited. No git action
  was taken. No live pilot URL was contacted; the production-startup proof
  used a throwaway local registry pointing at `127.0.0.1`.
