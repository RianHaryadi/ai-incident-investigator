STATUS: done

# FOLLOWUP-3-AUDIT — dead-man URL

Read-only audit. No source/config/test/git file changed. No network call, pilot
URL, secret, DB, deploy, or Hermes-Office access.

## CURRENT PATH

### Runner settings

`SmokeRunnerSettings` is narrow and bypasses app-wide production validation:

- `scripts/run_smoke.py:58-103` — `SmokeRunnerSettings` fields, defaults read
  from `Settings.model_fields`, and `load_smoke_settings()`.
- Current fields: `smoke_registry_path`, `smoke_retries`,
  `smoke_retry_delay_seconds`, `smoke_critical_interval_seconds`,
  `smoke_standard_interval_seconds`, `ingest_api_key`.
- `scripts/run_smoke.py:371-399` — `main()` loads narrow settings, loads the
  registry, opens one `httpx.Client(timeout=30.0)`, then calls `run_cycle()` or
  `run_forever()`.
- `SMOKE_DEADMAN_URL` is absent from source, tests, compose files, and
  `.env.example`.

### Cycle path

- `scripts/run_smoke.py:252-310` — `run_cycle()`:
  1. creates heartbeat points for every registry service;
  2. probes services whose due time has arrived (`:285-306`);
  3. appends probe metrics (`:308`);
  4. calls `post_metrics(...)` (`:309`);
  5. returns `list[ProbeResult]` (`:310`).
- `post_metrics()` at `scripts/run_smoke.py:119-145` returns `True` for an HTTP
  response below 400 and `False` for empty points, HTTP failure, or transport
  failure. It catches `httpx.HTTPError`; it does not raise for those failures.
- `run_forever()` at `scripts/run_smoke.py:313-343` catches exceptions from
  `run_cycle()` and continues after `sleep()`. A cycle exception is printed as
  `smoke: cycle failed (<exception class>)`.
- `run_forever()` currently has no success result from `run_cycle()` beyond the
  returned probe list, and no dead-man call path.
- `run_cycle()` currently discards the boolean returned by `post_metrics()`.
  Therefore caller cannot distinguish “probe cycle completed but metrics POST
  failed” from successful metrics delivery without changing the contract.

### Existing HTTP/error pattern

- `scripts/run_smoke.py:131-145` — `httpx.Client.post`, catches
  `httpx.HTTPError`, logs exception class only or HTTP status; never logs body,
  headers, or credential.
- `scripts/run_smoke.py:381` — one client timeout is currently 30 seconds.
  Dead-man request needs its own short timeout, not the general probe client
  timeout.
- `apps/api/tests/test_smoke_runner.py:119-136` — `Recorder` uses
  `httpx.MockTransport` and records requests.
- `apps/api/tests/test_smoke_runner.py:172-187` — existing transport/status
  failure tests for `post_metrics()`.
- `apps/api/tests/test_smoke_runner.py:595-623` — existing `run_forever()`
  exception-continuation seam.

## DECISION

### Dead-man method and payload

Use **GET**, no payload, with a short explicit timeout (recommended 3 seconds).
No repository pattern requires POST: this endpoint is a liveness signal, not an
application mutation. GET also avoids accidentally sending incident data or
credentials.

`SMOKE_DEADMAN_URL` empty/unset disables feature. Do not validate or contact it
when empty.

### Precise successful-cycle definition

Dead-man request runs exactly once after each cycle where both conditions hold:

1. all scheduled probe/version work completes without an exception; and
2. the metric batch POST returns `True`.

If a probe, `VersionStore`, deployment version POST handling, or any other
cycle work raises, `run_cycle()` raises and no dead-man request occurs.

If `post_metrics()` returns `False`, classify cycle as unsuccessful: probes may
have run, but the “probe/metrics cycle completed” contract did not complete
because the metrics batch was not accepted. No dead-man request occurs. This is
safer than claiming runner health to an external monitor while the API cannot
accept the runner's telemetry.

### Minimal implementation shape

Prefer preserving `run_cycle() -> list[ProbeResult]` for existing callers and
focused tests:

1. Add `deadman_url: str | None = None` to `run_cycle()` keyword arguments.
2. After the existing `post_metrics(...)`, capture its boolean:
   `metrics_ok = post_metrics(...)`.
3. If `metrics_ok and deadman_url`, call a new small helper
   `ping_deadman(client, deadman_url)`. Helper catches `httpx.HTTPError` and
   returns `False`; it logs only a redacted exception class or HTTP status.
4. `run_forever()` passes the configured URL into `run_cycle()`. No separate
   post-cycle call is needed, so a raised cycle cannot ping accidentally.
5. `--once`/`main()` also passes the same URL through `run_cycle()`.

This keeps successful-cycle gating at the exact point where metric POST result
is known. It avoids changing `run_cycle()` return type and avoids a new result
abstraction.

Dead-man helper contract:

```text
ping_deadman(client, url) -> bool
  empty URL: False, no request
  GET url, timeout=3.0
  status < 400: True
  status >= 400: False, log status only
  httpx.HTTPError: False, log exception class only
```

Do not log `url` itself: query strings may hold tokens. Do not log headers,
response body, or exception string (exception text can include URL).

Potential URL path/query marker is not needed for functionality; tests should
assert the request was sent to the exact URL, but logging assertions should
assert token marker is absent from captured output.

### Settings/env propagation

Add one field to `SmokeRunnerSettings` in `scripts/run_smoke.py:58-103`:

```python
smoke_deadman_url: str | None = None
```

The `BaseSettings` field naturally reads `SMOKE_DEADMAN_URL`; empty env becomes
an empty string, which the helper treats as disabled. Normalize with
`(settings.smoke_deadman_url or "").strip() or None` at the call seam if desired.

Default should not be copied from another config field: `SMOKE_DEADMAN_URL` has
no existing `Settings` field. `None` is the only required default.

Compose:

- `infra/docker-compose.yml:173-190` — local `smoke` uses `env_file: ../.env`,
  so no explicit compose entry is required; `.env`/`.env.example` value reaches
  the runner through `env_file`.
- `infra/docker-compose.prod.yml:149-168` — prod `smoke` uses explicit
  environment and has no `env_file`; add optional
  `SMOKE_DEADMAN_URL: ${SMOKE_DEADMAN_URL:-}` if production support is wanted.
  Do not make it required: empty/unset disables the best-effort signal.
- `.env.example:92-101` — add commented optional
  `# SMOKE_DEADMAN_URL=` with short note that it is a GET liveness URL and is
  disabled when empty. Do not add a token value.

No API setting or full `Settings` construction needed. No app-wide production
secret gate should be involved.

## FILES

### Required implementation files

- `scripts/run_smoke.py`
  - `SmokeRunnerSettings` (`:58-103`) — add `smoke_deadman_url`.
  - new `ping_deadman()` near `post_metrics()` (`:119-145`) — GET, short
    timeout, safe logs.
  - `run_cycle()` (`:252-310`) — gate ping on `post_metrics()` true.
  - `run_forever()` (`:313-343`) and `main()` (`:371-399`) — pass URL.
- `apps/api/tests/test_smoke_runner.py`
  - existing `Recorder`/MockTransport seam (`:101-136`);
  - add disabled, successful GET, non-2xx, transport failure, and cycle gating
    tests near current post/cycle tests.
- `infra/docker-compose.prod.yml`
  - optional `SMOKE_DEADMAN_URL` propagation only.
- `.env.example`
  - optional variable documentation only.

### Files not needed

- `scripts/run_scheduler.py`: dead-man belongs to smoke runner cycle; scheduler
  already monitors heartbeat and should not ping a second endpoint.
- `apps/api/app/smoke/probe.py`: no probe classification change.
- API app/config: no app-wide setting required.

## TESTS

Use real `httpx.MockTransport`, not a fake that bypasses `httpx.Client`.
Suggested focused tests:

1. `test_deadman_disabled_does_not_request`
   - URL `None` or `""`; call helper; assert `Recorder.requests == []`.
2. `test_deadman_success_uses_get_and_short_timeout`
   - Mock response 204 or 200; assert method `GET`, exact URL, timeout is
     `<= 3.0`; helper returns `True`.
3. `test_deadman_http_failure_is_best_effort_and_secret_safe`
   - URL includes `?token=deadman-marker`; response 503/body contains marker;
     assert false and captured output contains neither URL/query marker nor
     response body.
4. `test_deadman_transport_failure_does_not_raise`
   - MockTransport raises `httpx.ConnectError`; assert false and no raise.
5. `test_cycle_pings_once_after_successful_metrics_post`
   - Recorder returns 200 for metric POST and dead-man GET; run one cycle;
     assert exactly one GET.
6. `test_cycle_does_not_ping_when_metrics_post_returns_false`
   - Recorder returns 503 for metric POST; run one cycle; assert zero GET.
7. `test_cycle_does_not_ping_when_probe_cycle_raises`
   - monkeypatch `_probe` or `handle_version` to raise; run cycle expecting
     exception; assert zero GET. This pins “do not ping if run_cycle raised”.
8. `test_run_forever_continues_after_deadman_failure`
   - dead-man transport failure; `run_forever(iterations=2)` completes and
     sleeps twice; existing catch-all remains intact.
9. `test_production_runner_settings_accepts_deadman_env`
   - production env with unrelated app secrets absent; use
     `load_smoke_settings()` and assert `smoke_deadman_url`; no full Settings.

Existing runner tests should remain unchanged; `run_cycle`'s return type remains
`list[ProbeResult]` under the proposed diff.

## RISKS

- **False liveness if metrics POST is treated as advisory.** Current
  `post_metrics()` returns `False` rather than raising on API rejection. The
  proposed decision treats `False` as unsuccessful and suppresses dead-man,
  matching “probe/metrics cycle completed” and preventing a green signal when
  telemetry is not accepted.
- **Short timeout blocks cycle briefly.** Use 3 seconds; dead-man runs after
  metrics POST and is best effort. If it is called inside `run_cycle()`, its
  failure still returns false and never raises, so loop continues.
- **URL secret leakage.** Never log URL or `str(exc)`. Existing `httpx` exception
  strings can include the request URL; log `type(exc).__name__` only.
- **Metric POST may be accepted while dead-man fails.** This is expected: dead-
  man is advisory and external failure must not affect runner loop or retry
  semantics. It does not alter metric/store/version state.
- **Prod propagation is optional.** Adding an empty optional env entry keeps
  production behavior unchanged. If omitted, `SmokeRunnerSettings` already
  defaults disabled; explicit propagation is useful for operator clarity.
- **No pilot calls.** Tests use `httpx.MockTransport`; no real URL should be
  placed in tests or `.env.example`.

REPORT_READY: .loop/tasks/FOLLOWUP-3-AUDIT.result.md
