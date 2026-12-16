STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.
- No implementation or test changes made.

## CURRENT

### Settings and runner configuration

- `apps/api/app/core/config.py:240-254` contains smoke settings. Current fields include
  registry path, critical/standard probe interval and failure threshold, retries, retry
  delay, and heartbeat stale threshold. No 30-second heartbeat/deadman throttle setting
  exists in `Settings`.
- `scripts/run_smoke.py:58-105` defines `SmokeRunnerSettings`, sourcing existing defaults
  from `Settings.model_fields`. It already has `smoke_deadman_url: str | None = None` at
  `:94-95`; empty/unset disables deadman.
- `scripts/run_smoke.py:121-140` defines `DEADMAN_TIMEOUT_SECONDS=3.0` and
  `ping_deadman()`. Empty URL returns `False` with no request (`:127-128`); HTTP/transport
  failures are best-effort and secret-safe (`:129-140`).

### Current cycle path

- `scripts/run_smoke.py:299-360` `run_cycle()` builds heartbeat points before the due
  schedule (`:325-331`), probes only services whose due time has arrived (`:333-354`),
  then posts metrics (`:356-357`).
- Current `run_cycle()` calls `ping_deadman(client, deadman_url)` immediately after every
  successful metric POST (`:357-359`). It has no heartbeat throttle and no deadman throttle.
- `scripts/run_smoke.py:363-395` `run_forever()` owns `due` state (`:377`), invokes one
  `run_cycle()` per loop (`:379-391`), and sleeps `DEFAULT_SLEEP_SECONDS=5.0`
  (`run_smoke.py:55`, `:394`). It passes deadman URL from settings via `getattr`
  (`:390`), but the `main()` call path for non-`--once` currently passes only
  `ingest_key` at `:457-464`; this is a separate wiring concern: `run_forever()` passes
  `deadman_url=getattr(settings, "smoke_deadman_url", None)` itself, so normal loop path
  does reach the URL.
- `run_cycle()` accepts injectable `now: Callable[[], float]` for due scheduling
  (`:307-309`), but current `now` is only used for `due`; heartbeat/deadman calls have no
  fake-clock parameter/state.

### Current metric/deadman behavior

- Heartbeat metric construction is `apps/api/app/smoke/probe.py:316-329`; runner creates
  one heartbeat point per registry service each cycle (`run_smoke.py:325-331`), independent
  of tier due status. At default 5-second runner loop, this can POST heartbeat points every
  5 seconds even when no service probe is due.
- Deadman is a separate external GET. It is only called after `post_metrics()` returns
  `True` (`run_smoke.py:356-359`). This ordering is correct and must remain: a failed metric
  ingest must not produce a deadman ping.
- Existing tests already pin this ordering:
  `apps/api/tests/test_smoke_runner.py:767-812` (`test_cycle_pings_once_after_successful_metrics_post`,
  `test_cycle_does_not_ping_when_metrics_post_returns_false`) and
  `:814-850` (`test_cycle_does_not_ping_when_probe_cycle_raises`).
- Existing secret-safe deadman tests are at `test_smoke_runner.py:380-417`; env plumbing is
  tested at `:852-854`.

## DECISION

### Minimum design: one shared Settings-backed throttle interval

Use one new setting, not two:

```python
smoke_heartbeat_deadman_interval_seconds: int = Field(default=30, ge=1)
```

Reason: request asks “heartbeat/dead-man throttle” with same requested 30-second default,
and both are runner liveness emissions. One setting is minimum code/config surface and
keeps both independently throttled by separate timestamps. Separate heartbeat/deadman
settings add policy surface without current requirement. If operations later need unlike
cadences, split then with explicit product reason.

`SmokeRunnerSettings` must source this field default exactly like existing smoke settings:
`Settings.model_fields["smoke_heartbeat_deadman_interval_seconds"].default`, while allowing
`SMOKE_HEARTBEAT_DEADMAN_INTERVAL_SECONDS` env override through Pydantic settings.
No tier interval, failure threshold, scheduler interval, detection window, or rule config
changes.

### Required state and behavior

Keep independent monotonic timestamps, not one shared timestamp:

```python
@dataclass
class CycleThrottle:
    heartbeat_at: float | None = None
    deadman_at: float | None = None
```

Minimum equivalent structure may be a dict in `run_forever`; dataclass is clearer and
prevents heartbeat success from suppressing deadman success. `run_cycle()` receives the
state and the same fake-clock `now` callable already used for due scheduling.

Use `now()` from the cycle, and throttle only successful emissions:

- `heartbeat_due = heartbeat_at is None or now - heartbeat_at >= interval`.
- If due, include heartbeat points in the metric batch. If not due, omit heartbeat points.
- Do **not** advance `heartbeat_at` while metric POST fails. Advance it only after
  `post_metrics()` returns `True` for a batch containing heartbeat points. This avoids
  suppressing the next retry after failed ingest, while still allowing check metrics to
  retry according to existing cycle behavior.
- `deadman_due = deadman_at is None or now - deadman_at >= interval`.
- Call deadman only if all are true: `metrics_ok`, deadman URL non-empty, deadman due.
- Advance `deadman_at` only after `ping_deadman()` returns `True`. If deadman returns
  false or URL is empty, do not consume the successful timestamp; empty URL causes no
  request and remains disabled, while later configuration/state can become active.
- A deadman failure must not suppress the next attempt after interval; this is separate
  from metric ingest success.
- A successful metric ingest must not advance `deadman_at` unless a deadman request was
  actually due and succeeded.
- A successful deadman ping must not advance `heartbeat_at`.

State starts empty:

| Monotonic `t` | Heartbeat | Deadman | Expected |
|---:|---|---|---|
| `t=0` | due | due | successful metric batch includes heartbeat; after metric success, deadman GET occurs; set both timestamps to `0` only for successful operations |
| `t=5` | not due | not due | no heartbeat point; no deadman GET; check metric behavior remains governed only by tier due schedule |
| `t=29` | not due | not due | same as t=5 |
| `t=30` | due | due | heartbeat included and deadman GET attempted independently; each successful operation updates its own timestamp |

Failure cases:

- At `t=0`, metric ingest fails: no deadman call; heartbeat timestamp stays `None`; next
  cycle retries heartbeat immediately because it was never successfully ingested.
- At `t=0`, metrics succeed but deadman fails: heartbeat timestamp becomes `0`; deadman
  timestamp stays `None`; at `t=5` no deadman due if implementation treats failed attempt
  as retry-on-next-due? **Recommended exact semantics:** failed deadman should be retried at
  next cycle only when due by interval, so no request at t=5 and request at t=30. This
  bounds external deadman load while not losing eventual retry.
- At `t=30`, heartbeat succeeds but deadman fails: heartbeat timestamp updates to `30`,
  deadman timestamp remains `0` (or `None` if never succeeded); next deadman attempt is
  independently due at `t=60` when last success was `30`, or at `t=30` on every cycle if no
  success sentinel is used. Use last-attempt? No: use last **successful** timestamp plus a
  `deadman_attempted`/backoff state if immediate repeated retry is not desired. Minimum
  simpler contract: failed deadman attempts are not timestamped, so retry next cycle; but
  this causes repeated deadman requests every 5s during outage, violating throttle intent.
  Therefore use separate `deadman_next_at` initialized to current time after any attempt,
  and reset/advance on success; see exact recommended state below.

### Final exact throttle state recommendation

Use independent **next-allowed times** rather than last-success timestamps:

```python
@dataclass
class CycleThrottle:
    heartbeat_next_at: float = 0.0
    deadman_next_at: float = 0.0
```

At cycle time `t`, an emission is due when `t >= next_at`. For each operation:

- heartbeat: if due, include heartbeat in batch and set a local `heartbeat_attempted=True`;
  after `post_metrics()` success set `heartbeat_next_at = t + interval`. If post fails, leave
  `heartbeat_next_at` unchanged (`t`), so next cycle retries immediately. This prioritizes
  persistence retry over rate limiting after a failed write.
- deadman: only consider after `metrics_ok`. If URL empty, do nothing. If due, call
  `ping_deadman`; after **any attempted GET**, set `deadman_next_at = t + interval`, whether
  success or failure. This guarantees no more than one deadman GET per interval during an
  outage. A success and failure are independent of heartbeat timestamp.

This yields exact requested behavior at `t=0,5,29,30`: heartbeat and deadman at 0; neither
at 5/29; both due at 30. It also guarantees deadman only after successful metric ingest,
and deadman failure cannot cause a 5-second request storm.

Alternative is last-success + separate failure backoff; more code, no current benefit.

### Interaction with tier due schedule

Throttle is independent from `due`:

- `due` continues to decide HTTP checks only (`run_smoke.py:333-354`). Do not move or
  rewrite it.
- Heartbeat throttle state is runner-cycle state and must not be keyed by service tier.
  A no-service-due cycle may still emit a heartbeat when the 30s throttle is due.
- Deadman throttle is runner-cycle state and must not depend on any service being due. It
  can ping after a successful heartbeat-only metric batch because `metrics_ok=True`.
- At a cycle where no heartbeat is due and no checks are due, `points` may be empty. Current
  `post_metrics()` returns `False` on empty points (`run_smoke.py:152-153`), so this would
  prevent deadman. To preserve “deadman only after successful metric ingest” while keeping
  deadman cadence independent, the cycle must distinguish `metrics_to_post` from heartbeat:
  - existing check metrics are posted when checks are due;
  - heartbeat is posted only when heartbeat due;
  - if both are absent, no metric POST means no deadman call (there is no successful ingest
    to authorize it). This is correct and explicit; deadman cadence is independently
    throttled but gated by a successful metric ingest in the current cycle.
- If heartbeat due but no check due, heartbeat-only batch is non-empty and authorizes deadman
  after successful metric commit.
- If check metrics are due but heartbeat is not, check batch is non-empty and authorizes
  deadman after successful metric commit. This means deadman can ping at its own 30s due
  time even when heartbeat is not due, proving independence.

## TEST MAP

Owned files for later implementation:

- `apps/api/app/core/config.py` — add one Settings field, if orchestrator permits this
  outside the initial owned list; otherwise it must be explicitly added to ownership.
- `scripts/run_smoke.py` — add `CycleThrottle`, settings field wiring, `run_cycle()` throttle
  state/clock, `run_forever()` state initialization and pass-through. Existing deadman
  call remains after `metrics_ok`.
- `apps/api/tests/test_smoke_runner.py` — focused fake-clock tests.
- `.env.example` — document `SMOKE_HEARTBEAT_DEADMAN_INTERVAL_SECONDS=30` if env examples
  are part of implementation scope.
- `infra/docker-compose.prod.yml` — currently passes `SMOKE_DEADMAN_URL` only; no new value
  required because runner Settings reads env. Local compose uses root `.env` via `env_file`.
- `.loop/tasks/ROUND2-2.result.md` — handoff only.

Test cases, TDD vertical order:

1. **RED** default source: `Settings` field default is `30`; `load_smoke_settings()`
   exposes `smoke_heartbeat_deadman_interval_seconds=30`; env override works.
2. **RED** t=0: heartbeat metric and deadman GET both happen after metric POST success;
   order assert: metric POST before deadman GET.
3. **RED** t=5 and t=29: neither heartbeat point nor deadman GET is emitted when no check
   metric batch is due; due check behavior remains unchanged.
4. **RED** t=30: heartbeat and deadman independently emit again.
5. **RED** metrics POST failure: no deadman; heartbeat throttle does not advance; next
   successful cycle retries heartbeat.
6. **RED** deadman failure: no exception escapes; heartbeat timestamp still advances on
   successful metric POST; deadman is not attempted again before its 30s next-allowed time.
7. **RED** heartbeat success/deadman failure and heartbeat failure/deadman success prove
   timestamps are separate.
8. **RED** empty URL: no deadman request and no accidental URL logged; heartbeat throttling
   remains functional.
9. **RED** due schedule interaction: service probes at tier interval independently; heartbeat
   appears at 30s regardless of due service; deadman only follows a successful non-empty
   metric POST and does not depend on heartbeat being due.
10. Existing tests to preserve: `test_cycle_pings_once_after_successful_metrics_post`,
    `test_cycle_does_not_ping_when_metrics_post_returns_false`,
    `test_cycle_does_not_ping_when_probe_cycle_raises`, `test_run_cycle_respects_the_tier_interval`,
    deadman secret-safe tests (`test_smoke_runner.py:380-417`).

## FILES

### Current ownership mismatch

Brief says only `.loop/tasks/ROUND2-2-AUDIT.result.md` writable for this audit; no source
files were changed. For later implementation, exact files are:

1. `apps/api/app/core/config.py` — one new default-30 Settings field.
2. `scripts/run_smoke.py` — runner settings + independent throttle state + fake-clock
   behavior; preserve existing metric/deadman ordering.
3. `apps/api/tests/test_smoke_runner.py` — all focused tests.
4. `.env.example` — optional documentation of env override.
5. `infra/docker-compose.prod.yml` — no change required unless explicit env wiring is
   desired; current `SMOKE_DEADMAN_URL` wiring remains.
6. `.loop/tasks/ROUND2-2.result.md` — implementation handoff.

No `infra/docker-compose.yml` change is required: local smoke service already loads
`../.env` and `SmokeRunnerSettings` reads `SMOKE_HEARTBEAT_DEADMAN_INTERVAL_SECONDS`.

### New setting choice

One shared interval is minimum and matches identical requested default/cadence. Separate
state remains mandatory; shared timestamp would violate independent throttling.

## RISKS

- Existing current code already has deadman support, but no throttle. Adding a setting only
  in `Settings` is insufficient: `SmokeRunnerSettings` must explicitly source it, or the
  runner will ignore the new field/default.
- The brief's “deadman still only after successful metric ingest” means a cycle with no
  metric points cannot ping deadman. This is intentional; no fake/empty metric POST should
  be introduced merely to authorize external liveness traffic.
- If metrics contain only a heartbeat, heartbeat is both throttled and the persistence
  barrier for deadman. If metrics contain only check points, deadman still may ping when due;
  this proves independent throttles.
- Failed metric ingestion must not advance heartbeat throttle; otherwise monitoring can go
  silent for 30s after a failed write.
- Failed deadman ping must advance its next-allowed time to prevent a 5-second outage storm;
  this is different from heartbeat because deadman is external and has its own failure load.
- `run_cycle()` currently calls `post_metrics()` with heartbeat-only points every 5s. After
  throttle, points can be empty. Any implementation must preserve check metrics and avoid
  calling deadman after `post_metrics([])` returns `False`.
- Current `run_forever()` catches whole-cycle exceptions. Keep throttle state outside
  `run_cycle()` exception scope or initialize once before loop; otherwise a cycle exception
  can reset timestamps and defeat throttling.
- Use `time.monotonic()` for throttle, not wall-clock datetime; existing due schedule already
  uses monotonic `now` injection.
- Current `main()` `--once` passes deadman URL explicitly (`run_smoke.py:447-455`), while
  `run_forever()` derives it from settings (`:390`). Keep both paths consistent.
