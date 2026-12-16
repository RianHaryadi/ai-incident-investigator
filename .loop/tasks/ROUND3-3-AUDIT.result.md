STATUS: done

## SKILLS LOADED

- `test-driven-development` — loaded first through Hermes Brain MCP. Audit output is a RED-first test map with exact values; no implementation performed.

## CURRENT

`run_cycle()` in `scripts/run_smoke.py:309-395`:

- `scripts/run_smoke.py:335` — `current = now()` captured once at cycle start.
- `scripts/run_smoke.py:336` — `interval = float(settings.smoke_heartbeat_deadman_interval_seconds)` (default `30`, `apps/api/app/core/config.py:284`).
- `scripts/run_smoke.py:337` — `heartbeat_due = current >= cycle_throttle.heartbeat_next_at` — correct, uses the cycle-start reading.
- `scripts/run_smoke.py:352` — **`current = now()` inside the per-service loop**, reassigning the same variable on every service, including services that are then skipped by `continue` at `:354`.
- `scripts/run_smoke.py:353` — per-service due check `if next_at is not None and current < next_at: continue`.
- `scripts/run_smoke.py:355` — `schedule[key] = current + tier_interval_seconds(service.tier, settings)` — correctly uses the per-service reading.
- `scripts/run_smoke.py:386-394` — after the loop, the throttle state is updated with the **overwritten** `current`:
  - `:388` `cycle_throttle.heartbeat_next_at = current + interval`
  - `:391` `current >= cycle_throttle.deadman_next_at` (dead-man due decision)
  - `:394` `cycle_throttle.deadman_next_at = current + interval`
- `CycleThrottle` is a plain dataclass at `scripts/run_smoke.py:129-131` (`heartbeat_next_at`, `deadman_next_at`, both `0.0`).
- `run_forever()` calls `run_cycle()` at `scripts/run_smoke.py:433-443` without overriding `now=`, so production uses `time.monotonic` (`:319`).

`now()` is called exactly `1 + N` times per cycle (`N` = number of registry services): once at `:335`, once per service at `:352`.

## BUG

The cycle-start timestamp is captured once, then destroyed by loop reassignment. After the loop, `current` holds the **last** `now()` reading of the cycle (the last registry service), not the cycle-start reading. Three consequences, all in the same variable:

1. `scripts/run_smoke.py:388` — `heartbeat_next_at` is pushed to `last_reading + interval` instead of `cycle_start + interval`. The heartbeat is therefore suppressed for `interval + (last_reading - cycle_start)` seconds, i.e. the effective heartbeat period exceeds the configured interval by the time spent probing.
2. `scripts/run_smoke.py:391` — the dead-man due decision is made with the last reading, so a ping can fire **early** relative to the cycle start (when `deadman_next_at` sits between cycle start and the last reading) and its schedule is anchored to the wrong instant.
3. `scripts/run_smoke.py:394` — `deadman_next_at` is anchored to the last reading, compounding the drift.

In production the drift equals the wall time spent probing in the cycle (probes with retries and timeouts are seconds). With a fake clock whose reading changes per call, the drift is arbitrarily large and deterministic, which is what the RED test below pins.

The tier due schedule (`:355`) is **not** affected: it already uses the per-service reading and must keep doing so.

## FIX

Minimal, two renamed locals, no new abstraction:

- `scripts/run_smoke.py:335` — `cycle_now = now()` (immutable, cycle scope). Use it for:
  - `:337` `heartbeat_due = cycle_now >= cycle_throttle.heartbeat_next_at`
  - `:388` `cycle_throttle.heartbeat_next_at = cycle_now + interval`
  - `:391` `cycle_now >= cycle_throttle.deadman_next_at`
  - `:394` `cycle_throttle.deadman_next_at = cycle_now + interval`
- `scripts/run_smoke.py:352` — `service_now = now()` (per-service). Use it only for:
  - `:353` `if next_at is not None and service_now < next_at: continue`
  - `:355` `schedule[key] = service_now + tier_interval_seconds(service.tier, settings)`

The number and order of `now()` calls is unchanged (`1 + N`), so a fake-clock sequence stays aligned and no other caller changes.

## RED TEST

New test in `apps/api/tests/test_smoke_runner.py` (tracked file, append next to the other throttle tests around `:805` and `:1026`).

Fixture values:

- Registry with **two** services, each with one check, `tier: critical`, so the tier schedule uses `smoke_critical_interval_seconds = 60` (the `settings_for()` helper at `:96-105` already sets that).
- Throttle interval: `settings_for(smoke_heartbeat_deadman_interval_seconds=30)` → `interval = 30.0`.
- `throttle = CycleThrottle(heartbeat_next_at=0.0, deadman_next_at=150.0)`.
- Fake clock returning a fixed sequence, consumed in call order:

```python
readings = iter([0.0, 100.0, 200.0])
now = lambda: next(readings)
```

Call order: `0.0` = cycle start (`:335`), `100.0` = service A (`:352`), `200.0` = service B (`:352`).

One `run_cycle(...)` call with `due={}` (both services due), a `Recorder` whose transport answers `200` for everything, and `deadman_url="http://deadman.local/ping"`.

Expected after fix (RED against current code):

| Assertion | Expected | Current (buggy) |
|---|---|---|
| `throttle.heartbeat_next_at` | `30.0` (`cycle_now 0.0 + interval 30`) | `230.0` (`200.0 + 30`) |
| requests with path `/ping` | `0` (cycle start `0.0` < `deadman_next_at 150.0`) | `1` (`200.0 >= 150.0`) |
| `due[("svc-a", "prod")]` | `160.0` (`service_now 100.0 + 60`) | `160.0` (unchanged) |
| `due[("svc-b", "prod")]` | `260.0` (`service_now 200.0 + 60`) | `260.0` (unchanged) |

The two `due` assertions pin that the fix does not change tier scheduling, and the two throttle assertions are the ones that fail today.

Test name suggestion: `test_throttle_uses_cycle_start_time_not_last_service_reading`.

Guard against a vacuous test: the fake clock must be a strict iterator (not a constant lambda), otherwise `now()` would return the same value everywhere and the bug would be invisible. Also assert the number of `now()` calls is `3` so a future refactor that changes the call count is caught.

## FILES

- `scripts/run_smoke.py` — implementation (lines `:335`, `:337`, `:352`, `:353`, `:355`, `:388`, `:391`, `:394`).
- `apps/api/tests/test_smoke_runner.py` — RED test.

No other file needs a change: `CycleThrottle` (`scripts/run_smoke.py:129-131`), the setting (`apps/api/app/core/config.py:284`), and `run_forever()` (`scripts/run_smoke.py:433-443`) stay as they are.

## RISKS

- **Renaming only.** The change is local-variable naming plus reusing the correct value at three call sites. No behaviour outside the throttle timing changes.
- **Call-count coupling.** The RED test depends on `now()` being called `1 + N` times in that order. A later refactor that reads the clock differently would break the test; that is acceptable because the test asserts the intended ordering, and the fix preserves it deliberately.
- **Real-clock drift is small but nonzero.** In production the bug manifests as a heartbeat period longer than the configured 30 s by roughly the cycle's probe duration, and a dead-man decision made against a slightly later instant. The fake clock exaggerates it so the defect is deterministic and observable.
- **Existing throttle tests** (`apps/api/tests/test_smoke_runner.py:805`, `:981`, `:1026`, `:1064`) pass a constant `now=` per cycle, so they do not detect this bug and must keep passing unchanged after the fix.
- **Do not "fix" it by removing the per-service reading** — the tier due schedule legitimately needs the per-service instant.

REPORT_READY: .loop/tasks/ROUND3-3-AUDIT.result.md
