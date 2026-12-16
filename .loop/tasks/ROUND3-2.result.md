STATUS: done

# ROUND3-2 — Option A: internal_error probe failures + ticket reason

Branch `feat/smoke-monitoring`. Shared dirty tree; unrelated files preserved
(`.loop/state.md`, `eval/results/latest.json`, `apps/api/uv.lock`,
`eval/tests/test_log_forwarder.py`, `scripts/log_forwarder.py` untouched and unstaged).
No push, no deploy, no external HTTP.

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP. Applied: one focused
  failing test per behaviour, RED verified before each production edit, minimal
  implementation, focused + full gates green before commit.

## FILES CHANGED

Committed owned files only (7):

- `apps/api/app/smoke/probe.py`
  - Added `REASON_INTERNAL_ERROR = "internal_error"` and put it in the closed
    `FAILURE_REASONS` tuple.
  - Added `internal_error_result(service, check, *, error_type, duration_ms=0)`:
    a failed `ProbeResult` with `status_code=None`, `reason=REASON_INTERNAL_ERROR`,
    `detail=error_type` (exception **type name only**), duration clamped to ≥ 0.
    The helper takes no free-text message, so a URL/token/body cannot enter `detail`.
- `scripts/run_smoke.py`
  - The `_probe` exception branch now **appends** an internal-error observation to
    `results` instead of omitting the check. Siblings still continue; the
    `handle_version` boundary is unchanged (a probe that answered keeps its real
    outcome).
- `apps/api/app/services/alerting.py`
  - `build_ticket_request()` collects a deduplicated, sorted `failure_reasons` tuple from
    the failing `smoke_check_failed` evidence rows, restricted to the closed
    `FAILURE_REASONS` set, and the summary now carries
    `failure_reasons=<sorted,deduped>` (or `none`). `failed_checks` and the idempotency
    key are untouched.
- `apps/api/tests/test_smoke_probe.py` — closed-set pin now includes the new reason;
  4 new tests (declared reason, failed observation shape, no message leakage, duration
  clamp).
- `apps/api/tests/test_smoke_runner.py` — the probe-exception test now expects the
  internal-error observation; the old "all check exceptions post heartbeat only" test
  became "all check exceptions report internal errors".
- `apps/api/tests/test_smoke_detection.py` — new integration test: two `internal_error`
  observations create exactly one incident whose evidence relevance reason contains
  `internal_error`, and `evaluated_rules` stays 5.
- `apps/api/tests/test_ticket_provider.py` — 3 new tests: summary names
  `internal_error`; normal reasons are listed and deduplicated; an unknown free-text
  `reason` label never reaches the summary.

No migration, no config, no new state, no detection-rule change.

## COMMIT

`d312981 feat: surface internal smoke probe errors`

7 files, +324 / −10. No `.loop/*` and no unrelated file staged.

## BEHAVIOR

- A probe that raises before it can judge the service now produces a **failed**
  observation (`smoke_check_failed=1`, `labels.reason="internal_error"`,
  `labels.status_code=""`) instead of vanishing from the metric stream. The check is
  therefore counted by the existing tier streak (critical 2, standard 3) and, because the
  latest observation of that check is not a pass, `all_clear` stays false — the incident
  is no longer auto-resolved while the prober is broken.
- Only the exception **type name** reaches the result, the log line and the metric
  label. Message, URL, token, body, header and traceback never leave the process
  (`internal_error_result` has no parameter for them; the runner logs
  `error={type(exc).__name__}` only).
- Sibling checks are unaffected: one broken check no longer removes the others'
  observations, and the `handle_version` boundary still keeps a real probe outcome when
  version handling fails.
- Ticket summary is now
  `<title>; rule=<rule_id>; failed_checks=<names|none>; failure_reasons=<sorted,deduped|none>`.
  `internal_error` appears there, and so do the ordinary probe reasons
  (`timeout`, `bad_status`, …). `failed_checks` and the idempotency key
  (`sha256(fingerprint:deployment_event_id or 'none')`) are unchanged.
- Only reasons inside the closed `FAILURE_REASONS` set are trusted, so an ingest
  client cannot inject free text into a ticket payload.

## DETECTION

- `apps/api/app/services/detection.py` was **not** modified. The existing
  `smoke_check_failed` streak logic (`detection.py:657-667`) counts the internal-error
  observations like any other failure; the trust boundary
  (`detection.py:547-565`) already accepts them (unit `boolean`, value ∈ {0,1}, declared
  check name).
- Rule count unchanged: `evaluated_rules` stays **5** (`detection.py:1030`); the two
  pinned assertions in `apps/api/tests/test_incidents_api.py:211,231` still expect 5 and
  were not touched.
- One incident per (service, environment, rule): same fingerprint
  (`detection.py:108-118`), same DB partial unique index
  (`apps/api/app/models/incident.py:42-47`). Two internal-error observations therefore
  produce exactly one incident, proven by the new integration test.
- Evidence relevance reason comes from the metric's `reason` label, so it reads
  `smoke check 'api-health' failed at … (reason=internal_error)`.

## TICKET

- Create path (`detection.py:955-969` → `alerting.py:289`) and update path
  (`detection.py:1014-1026`) both use the same `build_ticket_request()`, so the reason
  is visible in create and update payloads alike.
- `failed_checks` and `idempotency_key` are unchanged — the new test asserts the key is
  still `sha256("internal-error-fingerprint:none")`.
- The webhook payload gains the reason only through the existing `summary` field
  (`apps/api/app/providers/tickets/webhook.py:33-52`); the request dataclass and the
  payload shape are untouched.

## RED-GREEN

Strict vertical TDD, one behaviour at a time.

**RED 1 — closed set + runner metric** (tests written first, image rebuilt so the
container actually had them):

```
FAILED tests/test_smoke_probe.py::test_failure_reasons_are_a_closed_set - Att...
FAILED tests/test_smoke_probe.py::test_internal_error_is_a_declared_failure_reason
FAILED tests/test_smoke_probe.py::test_internal_error_result_is_a_failed_observation_without_secrets
FAILED tests/test_smoke_probe.py::test_internal_error_result_never_carries_the_exception_message
FAILED tests/test_smoke_probe.py::test_internal_error_result_clamps_the_duration
FAILED tests/test_smoke_runner.py::test_probe_exception_keeps_sibling_metrics_and_safe_log
FAILED tests/test_smoke_runner.py::test_all_check_exceptions_report_internal_errors
FAILED tests/test_ticket_provider.py::test_ticket_summary_names_the_internal_error_reason
FAILED tests/test_ticket_provider.py::test_ticket_summary_lists_normal_failure_reasons
9 failed, 131 passed, 1 warning in 27.44s
```

The failures were the missing behaviour (`AttributeError: module 'app.smoke.probe' has no
attribute 'REASON_INTERNAL_ERROR'`, the old "first not in names" assertion, and the
missing `failure_reasons=internal_error` in the summary) — not import or harness errors.

**GREEN 1+2+3** after the minimal implementation:

```
140 passed, 1 warning in 29.70s
```

(the four files together: `test_smoke_probe.py`, `test_smoke_runner.py`,
`test_smoke_detection.py`, `test_ticket_provider.py`).

One intermediate failure was a test-expectation error of mine, not a product defect: the
all-exceptions test asserted the metric-name set without `smoke_check_duration_ms`, which
`metric_points()` also emits for every observation. The assertion was corrected to the
real contract before the final green run.

## GATES

| Gate | Command | Result |
|---|---|---|
| Focused Step 3 tests | `… run --rm api python -m pytest tests/test_smoke_probe.py tests/test_smoke_runner.py tests/test_smoke_detection.py tests/test_ticket_provider.py -q` | **140 passed** |
| Full backend suite | `… run --rm api python -m pytest -q` | **400 passed, 3 skipped** |
| Full `make test` | `make test` | **400 passed, 3 skipped** (backend) + **14 passed** (frontend, 3 files) |
| Build | `make build` | **exit 0**, API image built |
| Diff hygiene | `git diff --check -- <owned paths>` | clean (exit 0) |

Note on one flaky gate: an earlier `make test` run reported
`399 passed, 3 skipped, 1 error` with a psycopg `DeadlockDetected`, and a follow-up run
showed `1 failed, 397 passed, 2 errors` in `test_ingest_metrics.py`,
`test_alert_collector.py` and `test_operator_auth.py`. Those three pass in isolation
(`10 passed`) and both subsequent full runs are green (400 passed, 3 skipped). This is the
pre-existing order-dependent shared-test-database flakiness, not a regression from this
change: the touched code paths are the probe/runner/ticket modules, and none of the
flaky tests touch them.

## ASSUMPTIONS

- An internal error is a **failed observation**: the check was not proven healthy, so the
  streak counts it and the incident is not auto-resolved while the prober is broken.
  The incident title, severity (tier severity) and `failed_checks` remain identical to a
  genuine outage; only the reason distinguishes them — the user-approved Option A scope.
- The number of consecutive internal errors needed to open an incident is the existing
  tier threshold (critical 2, standard 3); no new configuration was added.
- `failure_reasons` is derived from the evidence rows only, so it appears once the failing
  observation is attached as evidence. A reason that is not in the closed
  `FAILURE_REASONS` set is dropped rather than rendered.
- The `reason` label is trusted only inside the closed set; the ingest endpoint is open to
  every holder of the ingest key, so arbitrary label text must not reach a ticket.
- The detection rule itself was intentionally left untouched (contract item 4).
