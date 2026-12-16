STATUS: done

## SKILLS LOADED

- `test-driven-development` — loaded first through Hermes Brain MCP. Applied RED-first with a strict fake clock, exact expected values, and an assertion that fails on the pre-fix code.

## FILES CHANGED

Owned product files only:

- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`

Not staged/committed: `.loop/*`, `apps/api/uv.lock`, `eval/results/latest.json`, `eval/tests/test_log_forwarder.py`, `packages/*`, `scripts/log_forwarder.py`, `.loop/state.md`.

## COMMIT

```text
9a060e2 fix: anchor smoke throttles to cycle start
```

No push/deploy/external HTTP.

## RED-GREEN

RED (before implementation change), focused runner suite:

```text
FAILED tests/test_smoke_runner.py::test_throttle_anchors_to_cycle_start_not_last_service_reading
1 failed, 46 passed, 1 warning in 5.30s
```

Failure detail:

```text
>       assert throttle.heartbeat_next_at == 30.0
E       assert 230.0 == 30.0
E        +  where 230.0 = CycleThrottle(heartbeat_next_at=230.0, deadman_next_at=230.0).heartbeat_next_at
```

RED test values: two critical-tier services, fake readings `[0.0, 100.0, 200.0]`, `smoke_heartbeat_deadman_interval_seconds=30`, `heartbeat_next_at=0.0`, `deadman_next_at=150.0`.

GREEN, focused runner suite:

```text
47 passed, 1 warning in 5.06s
```

## BEHAVIOR

- `scripts/run_smoke.py` — the cycle-start clock reading is now `cycle_now`, used only for:
  - heartbeat due comparison,
  - `heartbeat_next_at` update,
  - dead-man due comparison,
  - `deadman_next_at` update.
- The per-service reading is now `service_now`, used only for the service due
  comparison and the tier `schedule[key]` value.
- Clock call count and order unchanged: exactly `1 + N` readings per cycle
  (cycle start, then one per registry service).
- Tier schedule semantics unchanged: `schedule[("svc-a","prod")] == 160.0`,
  `schedule[("svc-b","prod")] == 260.0` (service reading + 60s tier interval).
- Throttle now anchored to the cycle start: `heartbeat_next_at == 30.0`
  (cycle start 0.0 + interval 30), and the dead-man is not due at the cycle
  start (0.0 < 150.0) so no dead-man request is sent.

## GATES

Full `make test`:

```text
401 passed, 3 skipped, 1 warning in 123.04s (0:02:03)
frontend: 3 test files, 14 tests passed
```

`make build`:

```text
exit 0
Image ai-incident-investigator-api Built
```

## ASSUMPTIONS

- Throttle decisions belong to the cycle start, not to the last per-service
  reading; the tier due schedule keeps the per-service reading.
- The number and order of clock reads is a pinned contract of the RED test
  (`consumed == [0.0, 100.0, 200.0]`), so a future refactor that changes the
  read count fails loudly instead of silently shifting throttle anchors.
- No other throttle, metric, dead-man, or schedule behaviour was changed;
  existing throttle tests (constant-clock variants) still pass unchanged.

REPORT_READY: .loop/tasks/ROUND3-3.result.md
