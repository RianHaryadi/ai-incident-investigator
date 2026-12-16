STATUS: done

# FOLLOWUP-2-AUDIT — critical smoke detection latency

Read-only audit. No source/test/config edits, no git mutation, no DB mutation, no deploy,
no external HTTP, no secrets, no shared/prod DB, no Hermes-Office. Only this artifact was
written.

Loaded first through Hermes Brain MCP:
- `systematic-debugging` — loaded successfully.
- `test-driven-development` — loaded successfully.

## PATH

### 1. Smoke HTTP probe → metric payload

| Stage | Evidence |
|---|---|
| Per-check HTTP probe | `apps/api/app/smoke/probe.py:143-221` — `probe_check()` calls `client.request()` with configured method, URL, timeout and redirects (`:157-168`), retries initial attempt plus configured retries (`:160`, default `smoke_retries=2` from `apps/api/app/core/config.py:251`), and returns `ProbeResult`. |
| Failure metric construction | `apps/api/app/smoke/probe.py:282-313` — `metric_points(results)` emits `smoke_check_failed` with `value=1` on failed probe / `0` on pass, `unit="boolean"`, labels `{check,status_code,duration_ms,reason}` (`:49-54`, `:71-79`, `:287-297`), plus duration metric. |
| Heartbeat | `apps/api/app/smoke/probe.py:316-329` — `heartbeat_point()` emits `smoke_runner_heartbeat`. Runner emits one per registry service every cycle before due filtering: `scripts/run_smoke.py:269-283`. |
| Metric POST | `scripts/run_smoke.py:308-310` — `points.extend(metric_points(results))`, then `post_metrics(...)`; `post_metrics()` is `scripts/run_smoke.py:119-145`, POSTing `{points: [...]}` to `METRICS_PATH = "/api/v1/telemetry/metrics"` (`:48`). It returns only after `client.post()` returns and treats HTTP `<400` as accepted (`:130-145`). |
| Version handling | `scripts/run_smoke.py:293-305` probes each due check, then `handle_version()`; deployment version changes can add a POST/re-probe before the final metric batch. This does not add detection invocation. |

Important ordering: runner finishes all due service/check probes, version handling, and
builds one batch; only then it POSTs metrics. Detection cannot be triggered from the
current runner path because no detection call exists after `post_metrics()`.

### 2. Metric endpoint → DB persistence

| Stage | Evidence |
|---|---|
| HTTP route/auth | `apps/api/app/api/v1/endpoints/telemetry.py:62-74` — `POST /api/v1/telemetry/metrics`; `Depends(enforce_ingest_auth)` (`:71`) and payload-size guard (`:72`). Under configured `INGEST_API_KEY`, `X-Ingest-Key` is required; local unset-key behavior is defined in `apps/api/app/api/v1/deps.py:38-78`. |
| Service persistence | `apps/api/app/services/telemetry.py:161-189` — validates each metric via `MetricPointIn`, resolves/creates `(service_name,environment)` through `_service_for()` (`:166-171`), calls `add_metric_point()` (`:172-180`), then `_commit(session,"metric points")` (`:188`). |
| Repository/model | `apps/api/app/repositories/telemetry.py:32-59` — `add_metric_point()` creates `MetricPoint` with `metric_name,value,unit,recorded_at,labels`; the session commit is owned by the telemetry service. `apps/api/app/models/telemetry.py:59-83` defines `MetricPoint` and the service/metric/time index. |
| Persistence boundary | `ingest_metrics()` does not return until `session.commit()` succeeds. A DB/commit failure raises `ApiError` (`telemetry.py:181-189`, `_commit()` `:106-124`). The runner's `post_metrics()` sees the HTTP response only after this endpoint has completed its commit path. |

Therefore a runner-triggered detection call must happen **after** `post_metrics()` returns
success. A `200` from this endpoint is the required persistence acknowledgment; calling
before it would create a race where detection queries no row.

### 3. Detection invocation and incident notification

| Stage | Evidence |
|---|---|
| Existing caller | `apps/api/app/api/v1/endpoints/detection.py:19-54` exposes `POST /api/v1/detection/run`; operator auth is `Depends(enforce_operator_auth)` (`:35-36`). It invokes `run_detection(db,payload)` (`:38`). |
| Current automated caller | `scripts/run_scheduler.py:131-152` `run_once()` POSTs `{"window_seconds": WINDOW}` to `/api/v1/detection/run`; header `X-Operator-Key` is added when `OPERATOR_KEY` is configured (`:133-140`). `scripts/run_scheduler.py:170-176` catches failure, then heartbeat check, then sleeps. |
| Scheduler defaults | `scripts/run_scheduler.py:23-25`: `API_URL` default `http://api:8000`, `INTERVAL` default `300`, `WINDOW` default `300`. |
| Local Compose | Current local Compose has a scheduler service with profile `scheduler` at `infra/docker-compose.yml:128-143`; it sets `SCHEDULER_API_URL=http://api:8000`, `SCHEDULER_INTERVAL_SECONDS=${...:-300}`, `SCHEDULER_WINDOW_SECONDS=${...:-300}` (`:128-133`) and invokes `scripts.run_scheduler` (`:135`). The local `smoke` service is separately defined at `infra/docker-compose.yml:99-117`; it probes the API and sends metrics but does not call detection. |
| Production Compose | `infra/docker-compose.prod.yml:169-188` defines scheduler; `SCHEDULER_API_URL=http://api:8000`, interval/window default 300 (`:174-179`), and requires `OPERATOR_API_KEY` (`:180-182`). `infra/docker-compose.prod.yml:149-167` defines the smoke runner; it has `APP_ENV=production`, `SMOKE_API_URL`, `SMOKE_VERSION_STATE_PATH`, and requires `INGEST_API_KEY` (`:154-165`), but no operator key. |
| Auth asymmetry | Smoke runner is intentionally not given `OPERATOR_API_KEY`; its current metric/deployment calls use ingest auth. `/api/v1/detection/run` requires operator auth (`detection.py:32-37`). A runner-triggered detection call therefore needs either (a) a separately authorized detection credential, or (b) a narrowly scoped internal trigger path that does not expose a general operator credential to the smoke container. Do **not** put `OPERATOR_API_KEY` into the smoke service merely to make this work. |
| Detection window | `apps/api/app/services/detection.py:640-647` (`run_detection()`): `_resolve_window()` is called first (`:647`); a caller-provided `window_seconds` or `Settings.detection_window_seconds` (default `300`, `config.py:184`) determines the window when no explicit boundaries are supplied. `scripts/run_scheduler.py` sends `window_seconds=300`. The smoke evaluator has its own tier lookback `interval × threshold` (current implementation `detection.py:625-635`), but this audit only maps latency; it does not change rule semantics. |
| Smoke critical policy | `apps/api/app/core/config.py:smoke_*` fields: `smoke_critical_interval_seconds=60` and `smoke_critical_failure_threshold=2` (`config.py:240-254`, exact fields `:246-247`); `tier_interval_seconds()` / `tier_failure_threshold()` map critical tier to these values in `apps/api/app/smoke/registry.py:189-202`. Thus critical smoke probes are scheduled every 60 seconds and require 2 consecutive failures. |
| Rule evaluation | Current `apps/api/app/services/detection.py:568-728` matches DB service to registry (`:599-623`), queries `smoke_check_failed` from `end - interval×N` to `end` (`:625-635`), validates unit/value/declared check (`:547-565`, `:636-640`), groups by check and evaluates last N (`:657-667`). Detection is invoked only by the scheduler today, not by metric ingest or smoke runner. |
| Incident persistence | `apps/api/app/services/detection.py:779-855` `_persist_incident()` fingerprints `(service.id,environment,rule_id)` (`:788-790`), creates one `Incident` (`:795-812`), calls evidence correlation (`:836-847`), then `run_detection()` commits the transaction (`:922-928` in current source). |
| Alert notification | `run_detection()` queues creation/resolution alerts and after commit dispatches them (`detection.py:932-948` current source); creation calls `alerting_service.notify_incident_created(...)`. The actual alert helper is `apps/api/app/services/alerting.py:113-145`: Telegram + generic webhook, both best-effort. Detection commit occurs before notification. |

## CURRENT LATENCY

### Current cadence arithmetic

Definitions:

- `P = 60s`: critical probe interval.
- `N = 2`: critical consecutive-failure threshold.
- `D = 300s`: scheduler interval and detection window.
- `J`: scheduling phase / relative timing between failure and the next probe, `0 ≤ J < P`.
- `C`: HTTP probe + retry time, including the configured two retries and retry delay;
  exact duration depends on timeout/transport and is not bounded by a small fixed value
  from source. The retry delay default is `1s`; each probe attempt timeout is check
  specific (`registry.py:50-57`, default 5s).
- `I`: metric batch ingest round trip and DB commit time.
- `X`: scheduler's time from one detection call to the next; default 300s.

Failure-to-N observation:

- First failed probe appears at the first due probe after failure: `J` (typical ≈30s,
  worst just under 60s).
- Second consecutive failed probe appears at the next critical due time: approximately
  `P = 60s` later (plus runner loop/scheduling jitter and probe/retry time).
- The metric batch containing that second failure is sent only after the cycle's due probes
  and retries complete; it is committed after the ingest endpoint's DB transaction.
- The scheduler then notices it only on the next detection request. Since scheduler/detection
  phase is independent, the wait after persistence is `0` to almost `X=300s` (typical
  ≈150s).

So:

```
failure → Nth failed observation ≈ J + P
        → metric commit + I
        → scheduler detection wait ∈ [0, 300s)
        → incident commit + alert
```

Typical current total: `30s + 60s + I + 150s ≈ 240s + I` (about 4 minutes,
ignoring request/DB queueing).

Cadence-only worst case: just under `60 + 60 + 300 = 420s`, plus C/I/DB/alert time.
The probe cycle itself can add retry time: a failed check has initial attempt plus two
retries (`probe.py:160-218`), so timeout/transport failures can add up to roughly three
attempts plus two configured retry delays for the check; for a default 5-second timeout,
roughly 17s before a failed result is available. If other due services/checks run in the
same cycle, batch submission waits for them too. Therefore no strict wall-clock upper bound
exists from the current code unless external HTTP/DB/request execution bounds and runner
queueing are bounded.

### Can current scheduler defaults guarantee <=2 minutes?

No. The second failure can be persisted around 120s after the original failure in the
worst cadence phase, then scheduler may wait almost 300s. Even with perfect request/DB
latency, the cadence-only bound is `<420s`; with retry/queue time it is larger.

## RECOMMENDATION

### Recommended smallest option: smoke-triggered detection after successful metric ingest

Add a narrow, runner-originated detection trigger **after** successful metric ingestion,
not a global cadence change:

1. `run_cycle()` probes and builds metrics as today.
2. `post_metrics()` returns `True` only after `POST /telemetry/metrics` receives a success
   response. The endpoint's service layer has already committed metric rows before it
   returns (`services/telemetry.py:161-189`), so this is the persistence barrier.
3. If the cycle contains at least one **critical-tier failed `ProbeResult`** (and preferably
   only a result whose metric batch was accepted), call a dedicated detection trigger with
   a bounded request window covering the tier streak. Do not trigger on standard failures.
4. Trigger at most once per cycle / ingest batch, not once per failed check. Add a small
   in-process cooldown/dedupe key such as `(service,environment)` with next-allowed monotonic
   time, or simply one trigger per successful metric batch containing a critical failure.
   The existing detection fingerprint makes repeated calls idempotent at incident level;
   rate limiting protects DB/alert load.
5. Auth: do not send `OPERATOR_API_KEY` to the smoke container. Smallest safe auth options:
   - **Preferred**: add a dedicated internal endpoint/credential specifically for smoke
     detection, accepted only from the smoke runner and scoped to running detection. The
     endpoint must be on the internal compose network, not public proxy, and must still
     invoke `run_detection` through the normal transaction boundary. This adds an API
     route/dependency and a dedicated secret, but preserves least privilege.
   - **Lower-diff alternative**: allow the runner to send a dedicated
     `SMOKE_DETECTION_API_KEY` header to the existing detection route only through a new
     dependency mode. Do not reuse `OPERATOR_API_KEY`; do not make the existing route
     accept the ingest key; do not add operator credentials to the smoke Compose service.
   - If the project explicitly accepts the smoke runner as an operator actor, a dedicated
     smoke-scoped key can be mapped to the existing operator dependency, but document that
     it grants detection execution only and test missing/wrong-key 401/503 paths.
6. Trigger must be fire-and-forget/best-effort from runner: a detection HTTP failure must
   never make the smoke metric batch look failed or stop future probes. Log only status /
   exception class, never headers or key.
7. The runner's critical tier is already in the loaded registry. Use the same registry
   entry/tier; do not duplicate interval or threshold config.

### Latency after recommended trigger

Once the Nth critical failure is included in a successful metric POST, the dedicated trigger
can run immediately after the POST returns:

```
failure → next critical probe J (<60s)
       → Nth probe next interval 60s
       → metric commit + I
       → immediate detection request + detection commit + alert
```

Cadence-only bound becomes approximately `<120s + C/I/detection/alert`, rather than
`<420s + ...`. With normal HTTP/DB timings this is about 60–120 seconds from the original
failure; from **Nth failure observed/committed** to incident is one ingest round trip plus
one detection round trip, typically sub-second to a few seconds. This is the smallest
change that meets “about ≤2 minutes” for critical smoke without changing other metric-rule
cadence.

Strict guarantee caveat: current code has unbounded external request/DB latency and a
5-second client timeout only on runner's shared client (`run_smoke.py:381`), so no software
change can promise a mathematical wall-clock guarantee without explicit timeout/load SLOs.
The recommendation guarantees the cadence component under the configured probe interval;
state this as an operational bound, not an absolute network guarantee.

### Alternatives

| Option | Latency | Load / blast radius | Verdict |
|---|---|---|---|
| **Smoke-triggered detection after successful ingest** | `<120s` cadence component; immediate after Nth metric commit | One extra detection call per successful batch containing a critical failure; must coalesce multiple checks/services and rate-limit. Other rules are evaluated on that call unless a dedicated smoke-only detection mode is added. | **Recommended smallest targeted change** |
| Reduce global scheduler interval to 60s | `<180s` cadence component after Nth failure (`scheduler wait <60s`), original path; typical lower | 5× scheduler detection calls versus 300s; every run reevaluates all services and all five rules; changes latency/load for unrelated metrics. Still not a strict ≤2m bound from first failure. | Reject: broad side effects |
| Add a second scheduler dedicated to smoke | Similar to 60s or configurable smoke cadence; still calls general `/detection/run` unless endpoint changes | Duplicate scheduler process, duplicate all-rule DB reads, auth/config/alert lifecycle; more Compose operational surface. | Reject: larger than trigger |
| Trigger from metric-ingest endpoint | Immediate after commit possible, but ingest path becomes coupled to detection and caller request latency; every producer can cause detection unless trust is separated; transaction/reentrancy/error isolation harder. | High coupling and potentially one detection per batch; current ingest endpoint is producer-facing. | Reject |

### Exact implementation ownership (if approved later; not changed in this audit)

| File | Ownership |
|---|---|
| `scripts/run_smoke.py` | Add post-ingest critical-failure detection trigger, bounded/coalesced per-cycle invocation, redacted failure handling. |
| `apps/api/app/api/v1/endpoints/detection.py` + `apps/api/app/api/v1/deps.py` | Dedicated smoke trigger endpoint/auth dependency or narrowly scoped credential mode; keep existing operator route contract unchanged. |
| `infra/docker-compose.yml`, `infra/docker-compose.prod.yml` | Pass only dedicated smoke detection credential if that auth design is approved; no operator key in smoke service. |
| `.env.example`, production config checker/docs | Document required dedicated key and validate production wiring without values. |
| `apps/api/tests/test_smoke_runner.py` | Verify no trigger before ingest success; trigger once after success; critical only; coalescing/cooldown; detection failure does not stop metric flow; no secret logs. |
| `apps/api/tests/test_operator_auth.py` or dedicated detection auth test | Verify dedicated key scope, missing/wrong key, existing operator auth unchanged. |
| `apps/api/tests/test_incidents_api.py` / integration test | Verify detection trigger produces incident from committed smoke metrics and remains idempotent. |
| `scripts/run_scheduler.py` | **No change recommended** for targeted option. |
| `apps/api/app/services/telemetry.py` | **No change recommended**; its commit is the persistence barrier. |

## TEST MAP

Strict TDD implementation map; no tests were written in this audit:

1. **RED** runner test: successful `post_metrics()` then critical failed result causes exactly
   one detection trigger; assert request order `metrics POST` before `detection POST`.
2. **RED** runner test: metric POST returns 4xx/transport error → no detection trigger;
   metric failure remains reported and future cycle continues.
3. **RED** runner test: standard-tier failure only → no smoke-triggered detection call.
4. **RED** runner test: multiple critical failed checks/services in one batch → one bounded
   trigger (or one per explicitly chosen service, but pin the chosen contract); no duplicate
   trigger within cooldown.
5. **RED** runner test: detection trigger 401/5xx/timeout logs only redacted status/class and
   does not raise or suppress later probes.
6. **RED** auth test: dedicated smoke credential accepted only for detection trigger;
   missing/wrong credential rejected; existing operator-key path unchanged; ingest key does
   not become detection authority.
7. **RED** integration test: metric POST commit then trigger run sees the newly committed
   metric and creates one `smoke_check_failed` incident; repeated trigger remains idempotent.
8. **RED** latency contract test: use a fake monotonic clock / mocked HTTP sequence to prove
   no detection request occurs before successful metric response and no more than the bounded
   trigger count occurs per cooldown.
9. Existing gates: focused smoke runner tests, auth/detection API tests, affected detection
   tests, full backend suite, `docker compose ... config -q`, and `git diff --check`.

## ASSUMPTIONS

- Critical tier policy is current defaults `60s interval / 2 failures`; standard is not
  included in the recommended fast trigger.
- The smoke runner's successful metric HTTP response is treated as an ingest persistence
  acknowledgment because `ingest_metrics()` commits before returning its response. This
  was verified from source; no live HTTP was made.
- The current scheduler is the only automated caller of `/api/v1/detection/run`; no hidden
  queue/worker caller was inferred. The route grep/read shows the scheduler path and the API
  endpoint.
- “About <=2 minutes” means cadence contribution from original failure to Nth critical
  observation plus immediate post-ingest detection, excluding unbounded network/DB failures;
  absolute latency cannot be guaranteed while the current client/DB paths have failure and
  queueing variability.
- A trigger at the end of one runner `run_cycle()` is coalesced per successful metric batch;
  multiple failed checks should not cause multiple identical detection runs. Whether the
  trigger should target all services in a batch or carry a service scope is a product/design
  decision; the safer default is one call with `service_name`/`environment` scope per
  affected critical service, bounded to one per service per cooldown.
- The dedicated trigger auth design is unresolved by code: existing detection requires
  `X-Operator-Key`; the smoke service has only ingest credentials. This is an explicit
  implementation decision, not permission to leak `OPERATOR_API_KEY` into the runner.
- No production action, source change, or test/DB mutation was performed.
