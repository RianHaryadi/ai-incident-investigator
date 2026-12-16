STATUS: done

# SMOKE-3A — Probe + runner implementation

Slice: `apps/api/app/smoke/probe.py` (finish existing partial work) +
`scripts/run_smoke.py` (new) + focused tests. Nothing else was touched.

## SKILLS LOADED

- `test-driven-development` — Hermes Brain MCP `hermes_skill_get(name="test-driven-development")`, loaded in full (v1.1.0) at the start of this session. Applied: RED-first per behaviour, one behaviour per test, real code over mocks (`httpx.MockTransport` exercises the real `httpx` client stack), a test that cannot fail is not a test, and the "a dirty worktree that already contains RED tests is a gift" rule for the pre-existing partial `probe.py`.
- `database-backed-feature-development` — loaded earlier in this session (body exceeded the MCP inline limit, persisted to a tool-results file); it informed the "never claim completion before executing the tests" rule.
- `security-audit` — loaded earlier in this session; applied to the runner: no credential in logs, no request/response body echoed on failure, header only sent when configured.

## FILES CHANGED

| File | Change |
|---|---|
| `apps/api/app/smoke/probe.py` | Finished. Added the missing `httpx.RequestError` fallback so every transport-level failure lands in the closed reason set instead of escaping as an exception. |
| `scripts/run_smoke.py` | **New.** The runner: registry loading, per-service tier scheduling, probe→metric reporting, version-change policy, deployment reporting, catch-all loop. |
| `apps/api/tests/test_smoke_probe.py` | **New.** 16 focused tests for the probe contract. |
| `apps/api/tests/test_smoke_runner.py` | **New.** 10 focused tests for the runner contract. |

No other file was created, edited, staged, committed, or deployed.

## RED EVIDENCE

RED was captured in the API container (the image does not mount source, so the
image was rebuilt first).

**RED 1 — probe: a request-level failure escaped the closed reason set.**

```
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_probe.py -q
FAILED tests/test_smoke_probe.py::test_probe_maps_any_transport_failure_to_the_closed_reason_set
1 failed, 15 passed, 1 warning in 1.93s
```

Cause: `probe_check` caught `httpx.TimeoutException` and `httpx.TransportError`
only. A bare `httpx.RequestError` (protocol error, invalid URL, too many
redirects) propagated out of the probe as an exception, so the failure reason
was not in the closed set — the metric label would have been missing and the
runner cycle would have died on it.

**RED 2 — runner: the module did not exist.**

```
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_probe.py tests/test_smoke_runner.py -q
ERROR collecting tests/test_smoke_runner.py
E   ModuleNotFoundError: No module named 'scripts.run_smoke'
```

(Implementation staged aside, then restored to `scripts/run_smoke.py` after the
RED run.)

## GREEN EVIDENCE

**Focused suite.**

```
$ docker compose -f infra/docker-compose.yml build api
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_probe.py tests/test_smoke_runner.py -q
26 passed, 1 warning in 2.86s
```

**Full backend suite — no regression.**

```
$ docker compose -f infra/docker-compose.yml run --rm api pytest -q
214 passed, 1 warning in 76.55s (0:01:16)
```

**Runner imports and exposes the expected contract inside the image.**

```
$ docker compose -f infra/docker-compose.yml run --rm api python -c \
    "import scripts.run_smoke as r; print('import ok', r.METRICS_PATH, r.DEPLOYMENTS_PATH)"
import ok /api/v1/telemetry/metrics /api/v1/deployments
```

## NOTES

**What the probe now guarantees** (`apps/api/app/smoke/probe.py`)

- Failure reasons are exactly `{timeout, connect_error, bad_status,
  assertion_failed, bad_redirect}`; every transport failure maps into it.
- A 200 that answers with the SPA shell is `assertion_failed`, not healthy —
  the body assertion runs on every response, status alone never decides.
- A redirect while `follow_redirects` is disabled is `bad_redirect`, checked
  **before** the status comparison.
- Initial attempt plus `retries` further attempts (default 2 → 3 calls), with
  the delay between attempts; a pass stops the retry loop.
- Duration is measured per attempt (`time.perf_counter`), never zero, and the
  last attempt's duration is the reported one.
- `extract_version` reads a dotted path out of the decoded body; the version
  reaches `ProbeResult.version` only for a passing check.

**Metric contract** (`metric_points`, `heartbeat_point`)

- `smoke_check_failed` — value `1` on failure / `0` on pass, unit `boolean`,
  labels exactly `check`, `status_code`, `duration_ms`, `reason`.
- `smoke_check_duration_ms` — value = measured milliseconds, unit `ms`,
  labels `check` + `status_code`.
- `smoke_runner_heartbeat` — value `1`, unit `boolean`, one per service per
  cycle.
- All points carry `service_name`, `environment`, `recorded_at` (UTC, ms
  precision, `Z` suffix).

**Runner behaviour** (`scripts/run_smoke.py`)

- Registry comes from `Settings.smoke_registry_path`; interval comes from the
  existing `tier_interval_seconds(tier, settings)` helper — no policy number
  is duplicated in the runner.
- Scheduling: one `due` map keyed by `(service name, environment)`; a service
  is probed when its due time has passed, then re-armed with the tier interval.
- Metric ingest: `POST {api}/api/v1/telemetry/metrics` with body
  `{"points": [...]}`. `X-Ingest-Key` is added **only** when
  `Settings.ingest_api_key` is set; it is never logged.
- Deployment ingest: `POST {api}/api/v1/deployments` with
  `service_name`, `environment`, `version`, timezone-aware `deployed_at`
  (`...Z`), and `metadata = {"source": "smoke-runner", "previous_version": ...}`.
  The deployments endpoint depends on `enforce_ingest_auth` only
  (`apps/api/app/api/v1/endpoints/deployments.py:37`) — it does **not** depend
  on the operator key, so the runner sends the ingest key and nothing else.
- Version policy: the first version observed is a **baseline** — stored, no
  deployment recorded. Only a *change* records a deployment; the store is
  updated and the check is re-probed immediately, without waiting for the next
  interval.
- Failure handling: a rejected or failed API call logs a redacted
  `HTTP <status>` or the exception class name only — never a header, never a
  body. The cycle loop catches every exception and continues, so the runner
  never exits because of a broken service, a broken API, or a broken registry.

**Follow-ups outside this slice (owned by SMOKE-3 / SMOKE-4, not touched here)**

- `infra/docker/api.Dockerfile` copies only `scripts/run_scheduler.py` and
  `scripts/__init__.py` into the **runtime** stage, so `scripts/run_smoke.py`
  is not in the production image yet. The dev stage copies the whole `scripts/`
  directory, which is why the container tests resolve `scripts.run_smoke`.
  The Dockerfile and the compose `smoke` service are outside SMOKE-3A ownership.
- The runner's heartbeat metric and the `smoke_check_failed` detection rule
  belong to SMOKE-4; nothing here depends on that rule.
- `run_smoke.py` currently writes its version state to `/tmp/smoke-versions.json`
  by default. A persistent path (named volume) belongs with the compose
  service definition.

**Constraints honoured**

- No scheduler, compose, config/registry, detection, alerting, README, other
  test, or `uv.lock` file was edited.
- No commit, stage, push, deploy, or DB mutation. No live pilot URL was
  contacted; every HTTP call in the tests goes through `httpx.MockTransport`.
- No secret was read or printed; `INGEST_API_KEY` is only ever read from
  `Settings` and sent as a header.
