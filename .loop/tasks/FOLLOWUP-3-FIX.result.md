STATUS: done

# FOLLOWUP-3 — dead-man gate and commit

## ROOT CAUSE

Prior `make test` failures reproduced alone as green:

- `tests/test_incidents_api.py::test_detection_endpoint_accepts_empty_body_and_is_idempotent` — isolated: `1 passed`.
- `tests/test_detection.py::test_repeated_run_creates_one_incident_and_identical_state` — isolated: `1 passed`.
- Ordered subset `tests/test_detection.py tests/test_incidents_api.py`: `22 passed`.

Conclusion: no proven fixture-isolation defect. Prior failures came from the
shared Compose DB state/order during earlier runs, not from dead-man code. No
fixture or unrelated test change made. No volume reset, assertion weakening, or
DB cleanup mutation performed.

## FILES CHANGED

Committed product files only:

- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`
- `infra/docker-compose.prod.yml`
- `.env.example`

`.loop/*`, `eval/results/latest.json`, `eval/tests/test_log_forwarder.py`,
`packages/investigator-client-py/`, `packages/investigator-client-ts/`, and
`scripts/log_forwarder.py` remained uncommitted/unrelated.

## COMMIT

```text
93196a1 feat: add smoke runner dead-man ping
```

Commit contains exact four product paths. No push/deploy.

## TESTS

Focused dead-man suite:

```text
27 passed, 1 warning in 3.07s
```

Full `make test`, repeated until real green:

```text
run 1: 356 passed, 3 skipped, 1 warning in 112.19s
        frontend: 3 test files, 14 tests passed
run 2: 356 passed, 3 skipped, 1 warning in 134.73s
        frontend: 3 test files, 14 tests passed
```

Build:

```text
make build
exit 0
Image ai-incident-investigator-api Built
```

## NOTES

- `SMOKE_DEADMAN_URL` blank/unset disables ping.
- Successful cycle requires probe/version work to complete and metric POST to
  return true. Dead-man GET runs once after that point.
- Metric rejection/transport failure and raised cycle suppress ping.
- Dead-man timeout is 3 seconds; failure is best effort.
- Logs contain only exception class or HTTP status, never URL/query token,
  headers, response body, or exception text.
- Production smoke service receives optional `${SMOKE_DEADMAN_URL:-}`.
- Local compose uses existing `env_file`; `.env.example` documents blank value.

REPORT_READY: .loop/tasks/FOLLOWUP-3-FIX.result.md
