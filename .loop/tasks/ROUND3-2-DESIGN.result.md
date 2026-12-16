STATUS: done

# ROUND3-2-DESIGN — probe exception observability (DESIGN ONLY, no implementation)

Read-only source audit plus a two-option design. No code, test, config, git, DB, network
or deploy mutation was performed. Only this artifact was written.

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.

## CURRENT PATH

### 1. Where a probe exception is produced and swallowed

| Stage | file:line | Behaviour |
|---|---|---|
| HTTP attempt classification | `apps/api/app/smoke/probe.py:169-217` | `probe_check()` catches `httpx.TimeoutException` (`:178`), `httpx.TransportError` (`:190`) and `(httpx.RequestError, httpx.InvalidURL)` (`:202`), mapping each to a `ProbeResult` with a reason from the closed set. |
| Everything else | `apps/api/app/smoke/probe.py:157-167` | `service.url_for(check)` (`:166`) and `client.request(...)` outside the caught httpx types (e.g. `httpx.InvalidMethod`, a bug in our own code) raise out of `probe_check()`. |
| Runner isolation | `scripts/run_smoke.py:362-371` | `run_cycle()` wraps `_probe(...)` in `except Exception`, prints `smoke: probe failed service=… check=… error=<TypeName>` (secret-safe: class name only) and **`continue`s** — the check produces **no `ProbeResult` and therefore no metric point at all**. |
| Version handling is a separate boundary | `scripts/run_smoke.py:373-393` | An exception inside `handle_version()` keeps the probe result and still reports it. |

Consequence today: an internal probe exception is visible **only in container stdout**.
Nothing reaches the API, so:

- the metric stream has no observation for that check in that cycle;
- `apps/api/app/services/detection.py:675-679` (`all_clear`) requires every declared check
  to have a *latest valid observation that is a pass*; a silent check makes
  `all_clear` false → the evaluation is `insufficient_sample`
  (`detection.py:680-694`), so **an open smoke incident for that service never
  auto-resolves** and no new incident explains why;
- a check that had a stale pass inside the lookback window can still satisfy
  `all_clear` → the incident may auto-resolve **while the check is actually broken**
  (false negative). Both directions exist today.

### 2. The closed probe reason set

- `apps/api/app/smoke/probe.py:35-47` — `REASON_TIMEOUT`, `REASON_CONNECT_ERROR`,
  `REASON_BAD_STATUS`, `REASON_ASSERTION_FAILED`, `REASON_BAD_REDIRECT` and the closed
  tuple `FAILURE_REASONS` ("a closed set, because they end up in the metric labels and in
  the detection rule", docstring `:6-19`).
- `apps/api/app/smoke/probe.py:71-79` — `ProbeResult.labels()` exports
  `{check, status_code, duration_ms, reason}`; `detail` is deliberately **not** exported.
- `apps/api/app/smoke/probe.py:282-313` — `metric_points()` emits
  `smoke_check_failed` with `value = 0 if passed else 1`, `unit="boolean"`.
- Pinned test: `apps/api/tests/test_smoke_probe.py:378-385` asserts the exact
  `FAILURE_REASONS` membership; `:305` and `:328` assert every probe reason is in it.

### 3. Detection consumption of the metric

| Stage | file:line | Behaviour |
|---|---|---|
| Trust boundary | `apps/api/app/services/detection.py:547-565` | `_is_valid_smoke_observation()` accepts a point only if `unit == SMOKE_UNIT` (`"boolean"`, `detection.py:56-57`), `value in (0, 1)`, and `labels["check"]` is a non-empty string **declared in the registry** for that service. The `reason` label is **not** validated and is not required. |
| Window | `detection.py:625-635` | `lookback = tier_interval * tier_failure_threshold`; `earliest = end - lookback` (tier cadence bound, not the request window). |
| Streak | `detection.py:657-667` | group by `labels["check"]`; the check fails when its **last N points all have `value == 1`**. |
| Clear verdict | `detection.py:671-707` | no failing check ⇒ clear only if every declared check's latest valid observation is `value == 0`; otherwise `insufficient_sample`. |
| Trigger | `detection.py:709-728` | one `RuleEvaluation` per service; `started_at` = oldest failing point, `peak_at` = newest failing point, `evidence_metric_ids` = the failing tail points. |
| Fingerprint | `detection.py:108-118` | `sha256(service_id:environment:rule_id)`; `RULE_SMOKE_CHECK = "smoke_check_failed"` (`detection.py:55`), title `"Smoke check failed"` (`:64`). One active incident per (service, environment, rule) is enforced by the DB partial unique index `uq_incidents_active_fingerprint` (`apps/api/app/models/incident.py:42-47`). |
| Persistence | `detection.py:779-855` | `_persist_incident()` creates or updates that single incident; `occurrence_count` increments whenever `latest_at` advances (`:828-834`); evidence correlation runs at `:836-847`. |
| Rule count | `detection.py:1030` | `evaluated_rules=len(RULE_TITLES)` → currently 5. Pinned in `apps/api/tests/test_incidents_api.py:211` and `:231`. |

### 4. Correlation / evidence / deployment for the smoke rule

- `apps/api/app/services/correlation.py:163-185` — explicit smoke branch (never falls through
  to the db_pool default at `:187`): only points with `value == 1` become candidates and
  the relevance reason embeds the metric's `reason` label:
  `smoke check '<check>' failed at <clock> (reason=<reason>)` (`:181-182`).
- `correlation.py:275-277, 287-291` — evidence window starts at `incident.started_at`;
  candidates are filtered down to the exact failing tail ids the evaluator passed
  (`RuleEvaluation.evidence_metric_ids`, `detection.py:89, 727`).
- `correlation.py:342-364` — deployment evidence is attached **only at incident creation**
  (`correlate_smoke_deployment=created` passed from `detection.py:846`), using the
  deploy-regression lookback (`detection_deploy_regression_window_seconds`) and the reason
  `"last deployment <version> <delta> before the failed check (correlation, not causal proof)"`
  (`correlation.py:243-252`).

### 5. Ticket provider invocation and dedupe

- `apps/api/app/services/alerting.py:66-78` — `failed_checks` is derived from evidence rows
  whose `metric_name == "smoke_check_failed"` and `value == 1`, taking `labels["check"]`.
  **The `reason` label is not carried into the ticket payload.**
- `alerting.py:90-93` — ticket summary = `title; rule=<rule_id>; failed_checks=<names>`.
- `alerting.py:34-36` — idempotency key = `sha256(fingerprint:deployment_event_id or 'none')`,
  so create/update/resolve of the same incident+deployment collapse onto one key.
- Create path: `detection.py:955-969` queues the alert, `:994-1012` dispatches after commit,
  `alerting.py:289` calls `send_ticket(event="create")`.
- Update path: `detection.py:1014-1026` sends `send_ticket(event="update")` for every
  detection run whose action is `updated` — i.e. **every repeated failed run produces a
  ticket update** (same idempotency key ⇒ provider-side dedupe).
- `apps/api/app/providers/tickets/webhook.py:33-52` — payload carries
  `failed_checks`, `summary`, `idempotency_key`, `event`.

## OPTION A — `internal_error` as a first-class probe reason

### Shape

1. `apps/api/app/smoke/probe.py`: add `REASON_INTERNAL_ERROR = "internal_error"` and
   include it in `FAILURE_REASONS` (the closed set becomes 6 members).
2. `apps/api/app/smoke/probe.py`: add a small constructor helper
   `internal_error_result(service, check, duration_ms, error_type)` returning
   `ProbeResult(passed=False, status_code=None, duration_ms=…, reason=REASON_INTERNAL_ERROR,
   detail=error_type)` — `detail` stays unexported, so only the **class name** can leak
   into logs, never a message, URL or token.
3. `scripts/run_smoke.py:362-371`: replace the bare `continue` with
   `results.append(internal_error_result(...))` so the check emits its normal
   `smoke_check_failed=1` observation (`probe.py:282-297`), carrying
   `labels.reason = "internal_error"`.

### N / default / config

- **No new config.** The number of consecutive internal errors required to open an incident
  is the tier threshold that already exists: `smoke_critical_failure_threshold=2`,
  `smoke_standard_failure_threshold=3` (`apps/api/app/core/config.py:275-276`, mapped to
  `tier_failure_threshold()` in `apps/api/app/smoke/registry.py:197-202`).
- No new metric name, no new unit, no new rule id ⇒ `evaluated_rules` stays **5**
  (`detection.py:1030`) and `apps/api/tests/test_incidents_api.py:211,231` need **no** update.

### Semantics that follow

- An internal error is now observationally identical to a service failure except for the
  `reason` label. It **counts toward the failure streak** (`detection.py:662-667`) and it is
  **not a pass**, so `all_clear` (`detection.py:675-679`) stays false → the incident is not
  auto-resolved while the prober is broken. This removes today's false auto-resolve and
  today's silence.
- The incident is the **same** incident as a real service failure (same rule id, same
  fingerprint `detection.py:108-118`), because the registry check name is the same. An
  internal error on `api-health` and a genuine outage of `api-health` share one incident,
  one title, one severity, one ticket key.

### Cost

- `apps/api/app/smoke/probe.py` (constant + tuple + helper),
  `scripts/run_smoke.py` (one handler), `apps/api/tests/test_smoke_probe.py` (closed-set
  pin at `:378-385` must gain the new member), new tests in
  `apps/api/tests/test_smoke_runner.py` and `apps/api/tests/test_smoke_detection.py`.
- **No migration**: metric points and incidents are generic rows; `rule_id` is
  `String(100)` (`apps/api/app/models/incident.py:87-89`).
- **No detection change** and **no correlation change** are required for the incident to
  appear; the reason label already flows into evidence
  (`correlation.py:181-182`).

## OPTION B — runner-internal counter, convert to an incident only after N consecutive internal errors

### Shape

1. `apps/api/app/smoke/probe.py`: **unchanged** — the closed probe reason set stays 5
   members, and `probe.py`'s contract keeps its current wording.
2. `scripts/run_smoke.py`: the probe exception handler no longer emits a metric point.
   Instead it increments a per-`(service, environment, check)` counter of **consecutive**
   internal errors and prints the same secret-safe line.
3. Only when the counter reaches **N** does the runner emit the ordinary
   `smoke_check_failed=1` observation (so the existing detection path, unchanged, opens the
   incident) — with `labels.reason = "internal_error"` so the evidence still explains the
   cause (`correlation.py:181-182`).
4. The counter is reset by any successful probe of that check.

### N / default / config

- New setting `smoke_internal_error_threshold: int = Field(default=3, ge=1)` in
  `apps/api/app/core/config.py` (next to the other `smoke_*` fields, `:275-284`), surfaced in
  `SmokeRunnerSettings` (`scripts/run_smoke.py:78-95`, following the existing
  `Settings.model_fields[...].default` pattern) and documented in `.env.example`.
- Interaction with the tier threshold: the runner emits one failing observation per cycle
  while the internal error persists, and detection still needs its own N consecutive
  failing points (`detection.py:662-667`). With `smoke_internal_error_threshold=3` and the
  critical tier N=2, an incident opens after **≈4 consecutive internal errors**
  (3 silent cycles, then 2 emitted failures). This coupling is the main design smell of
  option B.

### Persistence / state needed (explicitly required by the brief)

- The counter must **survive a runner restart**, otherwise a crash-looping prober never
  reaches N and the incident never appears — the exact failure this task exists to fix.
  It therefore needs a persistent store:
  - preferred: a sibling file next to the existing state file, e.g.
    `/var/lib/investigator-smoke/internal-errors.json`, written with the same
    temp-file + `Path.replace()` atomic pattern as `VersionStore.save()`
    (`apps/api/app/smoke/probe.py:389-397`);
  - rejected: extending `VersionStore` itself, because its on-disk schema is a flat
    `name|environment|check → version` map (`probe.py:344-345, 351-357`) and reusing it
    would couple two unrelated lifecycles;
  - rejected: an in-process counter only — restart loses it (the runner restarts on
    `restart: unless-stopped`, `infra/docker-compose.prod.yml:153`).
- With persistence in place the counters are per-check and survive restarts; with the
  registry and the state file both on the same named volume
  (`docker-compose.prod.yml:163-164`), the file must be writable by uid 10001 (the image
  runs as `USER app`, `infra/docker/api.Dockerfile:39`) — the same ownership problem the
  Round-2 image fix already solved for `/var/lib/investigator-smoke`
  (`RUN install -d -o app -g app /var/lib/investigator-smoke`, Dockerfile `:38`).

### Semantics that follow

- The first 1..N-1 internal errors stay **invisible** to the API, exactly as today: no
  metric, no incident, and an open incident for that service still cannot auto-resolve
  (`detection.py:675-679` false) — but it also cannot be *explained*.
- The incident raised after N is again the **same** incident as a genuine service failure
  (same rule id/fingerprint), so the distinction is only in the `reason` label inside the
  evidence rows.

### Cost

- `scripts/run_smoke.py` (counter, persistence, config plumbing), `apps/api/app/core/config.py`
  (one setting), `.env.example` (one line), new tests in
  `apps/api/tests/test_smoke_runner.py` (counter, restart persistence, N boundary) and
  `apps/api/tests/test_smoke_detection.py` (incident after N).
- **No migration**, **no rule-count change**, **no detection change**, **no correlation
  change**.
- Larger than A in files touched and in state machinery, and it *delays* the first
  observable signal.

## RECOMMENDATION

**Recommend Option A**, for these reasons, all verified in the current source:

1. **Smallest diff.** A touches the probe reason set, one runner handler, and the existing
   closed-set pin. It needs no new state file, no new counter, no restart semantics, no
   new config, no new metric name, no detection change, no correlation change and **no
   migration**. B adds a config key, a persistent store, a reset rule and a
   restart-safety contract — the exact class of bug the Round-2 volume ownership fix was
   about.
2. **It fixes the silent case at once.** Today a probe exception emits nothing, so the
   check is invisible and an incident can even auto-resolve on a stale pass. A makes the
   observation exist immediately: the streak logic (`detection.py:662-667`) sees it, and
   `all_clear` (`detection.py:675-679`) sees a non-pass, so the incident stays open instead
   of resolving while the prober is broken.
3. **No new failure surface for the detection engine.** A reuses the already-audited path:
   one fingerprint per (service, environment, rule) (`detection.py:108-118`), one incident,
   evidence limited to the failing tail (`correlation.py:287-291`), one deployment attached
   at creation (`correlation.py:342-364`), one ticket key (`alerting.py:34-36`).
4. **B's N is a second, coupled threshold.** The incident still needs the tier's own N
   consecutive failing points on top of the runner's N, so the effective trigger is a
   product of two numbers and is confusing to reason about ("N internal errors" is not
   "N failures"). The brief asks for a single explicit N; A gives exactly the tier
   threshold and no new knob.

Accepted cost of A, stated plainly: **an internal prober error is presented as a failed
smoke check.** The incident title, severity (`detection_smoke_critical_severity=ERROR`,
`config.py:225`) and the ticket `failed_checks` list are identical to a genuine outage.
Only the evidence relevance reason carries `(reason=internal_error)`
(`correlation.py:181-182`) and the runner's stdout line names the exception class
(`scripts/run_smoke.py:366-369`). If the operator needs "our prober is broken" to be
visually distinct from "the service is down", that needs a **separate rule id** (a new
`RULE_TITLES` entry ⇒ `evaluated_rules` 5→6 ⇒
`apps/api/tests/test_incidents_api.py:211,231` must change, plus a correlation branch and a
ticket payload field) — a strictly larger change, recommended only if the operator asks
for it.

### Smallest diff, exact N, config, files

- **N**: none added. The effective consecutive-internal-error count is the tier threshold
  already in `apps/api/app/core/config.py:275-276` (critical 2, standard 3) via
  `tier_failure_threshold()` (`apps/api/app/smoke/registry.py:197-202`).
- **New config**: none.
- **Files**: `apps/api/app/smoke/probe.py`, `scripts/run_smoke.py`,
  `apps/api/tests/test_smoke_probe.py`, `apps/api/tests/test_smoke_runner.py`,
  `apps/api/tests/test_smoke_detection.py`.
- **Migration**: none.

## DETECTION IMPACT

| Aspect | Option A | Option B |
|---|---|---|
| Metric emitted on internal error | `smoke_check_failed`, `value=1`, `unit=boolean`, `labels.reason="internal_error"` (`probe.py:282-297`) | none until the counter reaches N; then the same metric with `labels.reason="internal_error"` |
| Passes the trust boundary | yes: unit boolean, value ∈ {0,1}, check label declared (`detection.py:547-565`) | yes, same |
| Counted as a failure | yes (`detection.py:662-667`) | yes, only after N |
| Prevents auto-resolve while broken | yes — `all_clear` false (`detection.py:675-679`) | only after N; before N the check is silent, so `all_clear` is false **only if** it has no recent pass in the window; a stale pass can still let the incident auto-resolve (today's false negative) |
| Incident count / fingerprint | one incident per (service, environment, `smoke_check_failed`) — `detection.py:108-118` + `models/incident.py:42-47`; unchanged | identical |
| `occurrence_count` | increments on every run whose `latest_at` advances (`detection.py:828-834`) — internal errors inflate it, same as real failures | same, but only from the Nth internal error onward |
| Severity | tier severity (`config.py:225-226`), ERROR for critical — **a prober bug is graded like a critical outage** | identical |
| Rule count | `evaluated_rules` stays 5 (`detection.py:1030`); no pin change | identical |
| Restart behaviour | nothing to persist: the streak is rebuilt from stored metric points inside the tier lookback (`detection.py:625-635`) — restart-safe for free | needs a persisted counter; in-memory only ⇒ restart resets ⇒ a crash-looping prober never reaches N |
| False positive | a prober bug opens/updates the same incident as a real outage | same, delayed |
| False negative | none introduced; today's silence and stale-pass auto-resolve are both removed | the first N-1 internal errors remain invisible, and a stale pass can still auto-resolve before N |

## TICKET IMPACT

| Aspect | Option A | Option B |
|---|---|---|
| Create | `notify_incident_created` → `send_ticket(event="create")` (`alerting.py:289`, `detection.py:955-969, 994-1012`) | same, after N |
| Update on every repeated run | `detection.py:1014-1026` sends `event="update"` per updated action; same idempotency key (`alerting.py:34-36`) ⇒ provider dedupes | same |
| `failed_checks` | derived from evidence rows `smoke_check_failed` + `value==1` (`alerting.py:66-78`) ⇒ the affected check is listed, **indistinguishable from a real failure** | same |
| Reason visibility in payload | the `reason` label is **not** in the ticket payload; only the summary `title; rule=…; failed_checks=…` (`alerting.py:90-93`). The operator sees "Smoke check failed; rule=smoke_check_failed; failed_checks=api-health" with no hint that the cause was our prober | same |
| Deployment field | populated from deployment evidence (`alerting.py:51-65`) once attached at creation (`correlation.py:342-364`) | same |
| Idempotency key | unchanged: `sha256(fingerprint:deployment_event_id)` (`alerting.py:34-36`) | unchanged |

Optional refinement (needs approval, not part of the recommended diff): carry the distinct
`reason` labels into the ticket `summary` (or add an `internal_error` marker to
`failed_checks`) so the operator can tell a prober fault from a service outage without
opening the incident evidence.

## FILES

### Option A (recommended) — exact change set

- `apps/api/app/smoke/probe.py` — add `REASON_INTERNAL_ERROR` (near `:35-39`), extend
  `FAILURE_REASONS` (`:41-47`), add a result constructor next to `probe_check`
  (`:152-230`).
- `scripts/run_smoke.py` — replace the skip at `:362-371` with an emitted observation.
- `apps/api/tests/test_smoke_probe.py` — update the closed-set pin (`:378-385`); add
  "internal error ⇒ reason in FAILURE_REASONS" coverage.
- `apps/api/tests/test_smoke_runner.py` — new: an exception in `_probe` yields a
  `smoke_check_failed=1` point with `labels.reason == "internal_error"`, the check is not
  dropped, and no secret (message/URL/token) reaches the output.
- `apps/api/tests/test_smoke_detection.py` — new: N consecutive internal errors open one
  incident with the failing tail as evidence and `reason=internal_error` in the evidence
  relevance reason; a check that reports a pass afterwards clears the incident.
- No migration, no compose change, no `.env.example` change.

### Option B — exact change set

- `scripts/run_smoke.py` — counter, persistence, N gate, reset on success, config plumbing.
- `apps/api/app/core/config.py` — one new `smoke_internal_error_threshold` field.
- `.env.example` — one documented line.
- `apps/api/tests/test_smoke_runner.py` — counter/N/reset/persistence/restart tests.
- `apps/api/tests/test_smoke_detection.py` — incident only after N.
- `infra/docker/api.Dockerfile` — the new state path must exist and be owned by uid 10001,
  same pattern as the Round-2 fix (`:38`).
- No migration, no rule-count change.

### Both options leave untouched

`apps/api/app/services/detection.py` rule constants/evaluator, `apps/api/app/services/correlation.py`
branches, `apps/api/app/schemas/*`, `apps/api/app/models/*`, `apps/api/migrations/*`,
`apps/api/tests/test_incidents_api.py` (rule count stays 5), alerting/ticket providers,
compose files (unless B adds the state file path), `config/services.yaml`.

## TESTS

TDD plan (strict RED → GREEN, one behaviour per test).

**Option A**

1. RED `test_smoke_probe.py`: a synthetic non-httpx exception inside the probe path
   yields `ProbeResult(reason=REASON_INTERNAL_ERROR, passed=False)` and
   `reason in FAILURE_REASONS` (guards the closed-set contract at `:378-385`).
2. RED `test_smoke_runner.py`: `_probe` raising ⇒ the metric batch still contains a
   `smoke_check_failed` point with `value == 1` and `labels["reason"] == "internal_error"`,
   and the sibling check is unaffected.
3. RED `test_smoke_runner.py`: the output contains the exception **class name** and none of
   the message/URL/token (mirror the existing secret-safety assertions in
   `test_smoke_runner.py:1256-1260`).
4. RED `test_smoke_detection.py`: two consecutive internal-error points (critical tier)
   ⇒ exactly one incident, `rule_id == "smoke_check_failed"`, severity ERROR, evidence rows
   = the failing tail, relevance reason contains `internal_error`.
5. RED `test_smoke_detection.py`: an internal error followed by a pass ⇒ the incident
   auto-resolves after `detection_auto_resolve_clears` clear runs (no stale-pass
   auto-resolve while broken).
6. RED `test_smoke_detection.py`: `evaluated_rules == 5` (guards `detection.py:1030` and
   `test_incidents_api.py:211,231` against accidental widening).

**Option B** (same style, plus)

7. RED `test_smoke_runner.py`: 1..N-1 internal errors emit **no** failure point; the Nth
   emits exactly one `smoke_check_failed=1` point with `reason="internal_error"`.
8. RED `test_smoke_runner.py`: a successful probe resets the counter for that check.
9. RED `test_smoke_runner.py`: the counter survives a process restart (new store instance
   reads the persisted file) — the regression that distinguishes B from an in-memory
   counter.
10. RED `test_smoke_runner.py`: the counter file is written atomically (temp + replace) and
   is created with the same owner/permissions as the runner uid.

Gates for either option: focused `tests/test_smoke_probe.py`, `tests/test_smoke_runner.py`,
`tests/test_smoke_detection.py`; affected `tests/test_detection.py`,
`tests/test_incidents_api.py`, `tests/test_lifecycle.py`, `tests/test_ticket_provider.py`;
full backend suite; `make build`; `docker compose ... config -q` for local and prod.

## OPEN DECISION

1. **Option A or B?** Recommendation: A (smallest diff, no new state, no migration, fixes
   the silent case immediately). B is preferable only if the operator insists that a
   prober fault must not be able to open a smoke incident at all — in which case B still
   opens an incident after N, so the real requirement would be a *separate rule id*, which is
   larger than both options.
2. **Should an internal error be visually distinct from a service outage?** Today it is
   not: same title, same tier severity, same `failed_checks` in the ticket; only the
   evidence reason and the runner log distinguish them. If distinctness is required, that
   is a separate, larger change (new rule id ⇒ `evaluated_rules` 5→6 ⇒
   `apps/api/tests/test_incidents_api.py:211,231` update, new correlation branch, ticket
   payload field). Needs an explicit decision before implementation.
3. **Should the ticket summary carry the reason?** Currently the `reason` label never
   reaches the ticket payload (`alerting.py:66-93`). Adding it is a one-line-ish change in
   `alerting.build_ticket_request` but touches a shared payload builder; decide whether to
   include it in this slice or leave it to the ticket-provider slice.
4. **Is a one-cycle internal error enough to raise?** Under A the answer is governed by the
   tier threshold (2/3). If the operator wants a *different* number of consecutive
   internal errors than the tier failure threshold, that is a new setting (option B shape)
   and must be specified explicitly (proposed default 3 in the earlier analysis; under A
   there is no separate number at all).
5. **Escalation of a broken prober:** neither option pages differently — a prober fault
   and a critical outage both produce an ERROR-severity incident and both notify Telegram.
   If the prober fault must be quieter, that is a severity decision, not a detection one.
