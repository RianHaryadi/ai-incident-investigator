STATUS: done

# FOLLOWUP-3 — SMOKE_DEADMAN_URL

## SKILLS LOADED

- `test-driven-development` — loaded first through Hermes Brain MCP. Applied RED→GREEN with MockTransport and exact cycle-gating assertions.
- Audit handoff read: `.loop/tasks/FOLLOWUP-3-AUDIT.result.md`.

## FILES CHANGED

Owned source/config/test files:
- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`
- `infra/docker-compose.prod.yml`
- `.env.example`
- `.loop/tasks/FOLLOWUP-3.result.md`

No unrelated files staged or committed. `.loop/*` excluded from commit.

## COMMIT

Not committed yet. User requested commit, but commit action was not performed because full `make test` did not reach green after two runs.

## BEHAVIOR

- `SmokeRunnerSettings.smoke_deadman_url` reads `SMOKE_DEADMAN_URL`; blank/unset disables.
- `ping_deadman()` uses GET with explicit `3.0s` timeout.
- Logs only exception class or HTTP status. No URL, query token, headers, response body, or `str(exc)`.
- `run_cycle()` pings exactly once only when scheduled probe/version work completes and `post_metrics()` returns `True`.
- No ping when probe/version work raises.
- No ping when metric POST returns false or fails transport.
- Dead-man failure remains best effort and does not exit `run_forever()`.
- Prod compose propagates optional `${SMOKE_DEADMAN_URL:-}`.
- `.env.example` documents blank optional value only.
- Local compose already passes root `.env` through `env_file`; no local compose edit needed.

## RED-GREEN

RED focused run after adding tests, before implementation:

```text
ImportError: cannot import name 'ping_deadman' from 'scripts.run_smoke'
```

After implementation, one compatibility issue surfaced in existing
`test_run_forever_survives_a_failing_cycle`: test settings object lacked the new
attribute. Fixed with `getattr(settings, "smoke_deadman_url", None)` at the
runner call seam. This preserved old callers.

Focused GREEN:

```text
pytest tests/test_smoke_runner.py -q
27 passed, 1 warning in 3.09s
```

Tests cover disabled URL, GET success, short timeout path, HTTP failure and
secret-safe logging, transport failure, successful-cycle ping, metric failure
suppression, raised-cycle suppression, and env loading.

## GATES

`make build`:

```text
exit 0
Image ai-incident-investigator-api Built
```

`make test` was run twice as requested. Both runs failed with 1 failure among
355 passed and 3 skipped:

```text
run 1: 1 failed, 355 passed, 3 skipped
  tests/test_incidents_api.py::test_detection_endpoint_accepts_empty_body_and_is_idempotent
run 2: 1 failed, 355 passed, 3 skipped
  tests/test_detection.py::test_repeated_run_creates_one_incident_and_identical_state
```

Failure is unrelated dirty-tree/order-dependent DB contamination: the failing
assertions see multiple services/rows from the shared Compose PostgreSQL state,
while this change only touches smoke runner dead-man behavior. No unrelated
source/test was changed to mask it. Full green gate remains blocked, so no
commit was made.

Scoped `git diff --check`: clean.

## ASSUMPTIONS

- Metric POST `False` means cycle unsuccessful; dead-man suppressed. This avoids
  reporting liveness while telemetry delivery is rejected.
- GET chosen because dead-man is liveness signaling, not mutation.
- Timeout fixed at 3 seconds, within requested limit.
- No pilot/external URL was contacted; all dead-man tests use `httpx.MockTransport`.

REPORT_READY: .loop/tasks/FOLLOWUP-3.result.md
