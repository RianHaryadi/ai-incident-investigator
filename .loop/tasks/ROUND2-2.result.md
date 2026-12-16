STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.
- Read `.loop/tasks/ROUND2-2-AUDIT.result.md`; broad audit not repeated.

## FILES CHANGED

Committed owned product/test/config files only:

- `apps/api/app/core/config.py`
  - Added `smoke_heartbeat_deadman_interval_seconds: int = Field(default=30, ge=1)`.
- `scripts/run_smoke.py`
  - `SmokeRunnerSettings` sources shared setting and env override.
  - Added `CycleThrottle` with independent `heartbeat_next_at` and `deadman_next_at`.
  - Heartbeat points emitted only when due.
  - Heartbeat next time advances only after successful non-empty metric POST.
  - Deadman only runs after successful metric POST, nonblank URL, and due state.
  - Any attempted deadman GET advances deadman next time by 30s, including failure.
  - Empty metric batches are not POSTed; no deadman follows empty batches.
  - `run_forever()` owns persistent throttle state; `--once` gets fresh state.
- `apps/api/tests/test_smoke_runner.py`
  - Added setting/env, fake-clock t=0/5/29/30, metric-failure retry, deadman-failure
    rate-limit, independent throttle, no-heartbeat check-only authorization tests.
- `.env.example`
  - Added `SMOKE_HEARTBEAT_DEADMAN_INTERVAL_SECONDS=30`.

No Compose change required. Existing tier schedule/rules unchanged. Unrelated dirty files
untouched; no `.loop/*` staged.

## COMMIT

`f71b46f feat: throttle smoke liveness signals`

No push/deploy.

## BEHAVIOR

- `t=0`: heartbeat points included; metric POST succeeds; deadman GET runs if URL set;
  heartbeat and deadman advance their own next times.
- `t=5`, `t=29`: no heartbeat when not due, no deadman when not due.
- `t=30`: heartbeat and deadman independently due again.
- Metric POST failure: deadman skipped; heartbeat remains due and retries next cycle.
- Deadman failure: heartbeat remains successful; deadman next attempt delayed 30s, preventing
  5-second outage storm.
- Empty URL: no request and no deadman timestamp advance.
- Check-only metric batch may authorize due deadman even when heartbeat is not due.
- Heartbeat throttle is independent from per-service `due` tier scheduling. Existing check
  probe intervals remain unchanged.
- Secret-safe deadman logging remains unchanged: URL, query, headers, body, and exception
  text are not logged.

## RED-GREEN

New regression tests added before implementation. RED observed after rebuilding image so
container included the new test:

```text
FAILED tests/test_smoke_runner.py::test_runner_liveness_interval_defaults_to_30_and_reads_environment
1 failed, 1 warning
```

GREEN focused runner suite:

```text
40 passed, 1 warning in 3.95s
```

## GATES

Full `make test`:

```text
Backend: 381 passed, 3 skipped, 1 warning
Frontend: 3 files passed, 14 tests passed
```

`make build`:

```text
API image built successfully
```

Diff hygiene:

```text
git diff --check: exit 0
```

Commit scope verified: 4 files, 130 insertions, 8 deletions. Current remaining dirty
paths are unrelated `.loop/state.md`, `eval/results/latest.json`, and pre-existing
untracked task/other files; none belong to commit.

## ASSUMPTIONS

- One shared 30-second setting is minimum policy surface; separate next-at state preserves
  independent heartbeat/deadman throttles.
- Deadman remains gated by successful non-empty metric POST. No empty POST is synthesized
  merely to authorize an external ping.
- Failed deadman attempts are rate-limited by advancing `deadman_next_at`; failed metric
  ingest does not advance heartbeat.
- `run_forever()` persistent state is required for throttle behavior across its 5-second
  loop; `--once` intentionally starts fresh state.
- Existing `run_cycle()` callers without a throttle object remain compatible: a local
  throttle is created for that call, while production loop passes persistent state.
