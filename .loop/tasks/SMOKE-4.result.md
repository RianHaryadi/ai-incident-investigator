STATUS: done

# SMOKE-4 — `smoke_check_failed` detection rule

Implementation of the detection rule planned in `.loop/tasks/SMOKE-4-AUDIT.result.md`.
No git action, no deploy, no live pilot URL, no shared/prod DB.

## SKILLS LOADED

| Skill | Source | Status |
|---|---|---|
| `test-driven-development` | Hermes Brain MCP `hermes_skill_get(name="test-driven-development")` | loaded in full (v1.1.0). Applied: one failing test per behaviour, RED verified before the implementation, fix the code and never the assertion, "a test that passes without asserting anything is worse than no test", "pinned registry counts rot on expansion" (the `evaluated_rules` count was updated in the same change). |
| `database-backed-feature-development` | Hermes Brain MCP `hermes_skill_get(name="database-backed-feature-development")` | loaded earlier in this session (body exceeded the MCP inline limit and was persisted to a tool-result file; the transaction/migration/verification sections were read from it). Applied: "never claim completion before executing the relevant tests and migrations" — every gate below was really run in the container. |

## FILES CHANGED

| File | Change |
|---|---|
| `apps/api/app/services/detection.py` | `RULE_SMOKE_CHECK = "smoke_check_failed"` + `RULE_TITLES` entry `"Smoke check failed"`; `_smoke_registry()` loader (one per detection run, degrades to a warning); `_evaluate_smoke_check()` evaluator; the evaluator added to the per-service evaluation tuple. |
| `apps/api/app/services/correlation.py` | `RULE_SMOKE_CHECK` constant; an explicit smoke branch in `_metric_candidates` (failing observations only, reason names the check and the failure reason) — the rule never falls through to the `db_pool` default; a smoke-specific deployment branch that attaches only the last deployment before the streak, using the deploy-regression lookback and the reason `"last deployment {version} {delta} before the failed check (correlation, not causal proof)"`. |
| `apps/api/app/core/config.py` | Two new severity settings: `detection_smoke_critical_severity` (default `Severity.ERROR`) and `detection_smoke_standard_severity` (default `Severity.WARNING`). Tier, interval and threshold stay where they already live (`smoke_*` settings + the registry) — no duplicate policy. |
| `apps/api/tests/test_smoke_detection.py` | **New.** 15 tests covering the whole contract. |
| `apps/api/tests/test_incidents_api.py` | The two pinned `evaluated_rules == 4` assertions updated to `5` (the rule count grew by one). |

Not touched: smoke runner/probe/registry, `config/services.yaml`, alerting, ticket
provider, models, migrations, compose, Dockerfile, README/docs, other tests,
`.env`, git state.

## RED EVIDENCE

```
$ docker compose -f infra/docker-compose.yml build api
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_detection.py -q
FAILED tests/test_smoke_detection.py::test_consecutive_failures_create_one_incident
FAILED tests/test_smoke_detection.py::test_a_pass_breaks_the_streak - Attribu...
FAILED tests/test_smoke_detection.py::test_fewer_failures_than_the_threshold_create_no_incident
FAILED tests/test_smoke_detection.py::test_two_failing_checks_create_one_incident_with_evidence_for_both
FAILED tests/test_smoke_detection.py::test_evidence_reason_names_the_check_and_the_failure_reason
FAILED tests/test_smoke_detection.py::test_the_latest_deployment_before_the_streak_is_attached
FAILED tests/test_smoke_detection.py::test_two_detection_runs_do_not_duplicate_the_incident_or_the_evidence
FAILED tests/test_smoke_detection.py::test_a_pass_after_the_incident_auto_resolves_it
FAILED tests/test_smoke_detection.py::test_a_service_missing_from_the_registry_is_not_evaluated
FAILED tests/test_smoke_detection.py::test_a_broken_registry_does_not_break_the_other_rules
FAILED tests/test_smoke_detection.py::test_a_standard_tier_streak_spanning_more_than_the_window_triggers
FAILED tests/test_smoke_detection.py::test_severity_follows_the_service_tier
12 failed, 3 passed, 1 warning in 2.49s
```

The failures were the missing behaviour — `detection.RULE_SMOKE_CHECK` did not
exist (`AttributeError`), no incident was created, no smoke evidence was
attached, and the severity test found no smoke incident at all.

## GREEN EVIDENCE

Focused — the new file:

```
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_detection.py -q
15 passed, 1 warning in 8.07s
```

Affected detection / correlation / lifecycle / incident tests:

```
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_detection.py tests/test_incidents_api.py tests/test_lifecycle.py \
           tests/test_new_rules.py tests/test_smoke_registry.py \
           tests/test_scenario_db_pool_exhaustion.py -q
53 passed, 1 warning in 37.26s
```

Full backend suite:

```
$ docker compose -f infra/docker-compose.yml run --rm api pytest -q
243 passed, 1 skipped, 1 warning in 85.40s (0:01:25)
```

Eval contract tests:

```
$ docker compose -f infra/docker-compose.yml run --rm api pytest eval/tests -q
16 passed in 0.15s
```

## NOTES

**The rule.** `_evaluate_smoke_check` reads `smoke_check_failed` metric points,
groups them per `labels["check"]`, and treats the **last N** observations of a
check as the streak: the check is failing when the streak has N entries and
every one of them has `value == 1`. A `value == 0` (a pass) inside the tail
breaks the streak — a pass is recorded in the same metric, which is why the
rule looks at values and not at row counts.

- `N` = `tier_failure_threshold(tier, settings)`; the tier comes from the
  registry, matched by `(service.name, service.environment)`.
- The lookback is `tier_interval_seconds(tier, settings) * N` (120 s for the
  critical tier, 900 s for the standard tier) and it **overrides** the request
  window: `earliest = min(window_start, window_end - lookback)`. Without this a
  standard-tier streak (3 failures, 300 s apart) can never fit into the
  default 300 s detection window — pinned by
  `test_a_standard_tier_streak_spanning_more_than_the_window_triggers`.
- One `RuleEvaluation` per service (not per check): the fingerprint is
  `incident_fingerprint(service, environment, rule)`, so two failing checks of
  one service share one fingerprint and therefore produce **one** incident whose
  reason lists every failing check. The DB partial unique index
  `uq_incidents_active_fingerprint` is the real guarantee; the second detection
  run updates the existing incident and adds no duplicate evidence
  (`test_two_detection_runs_do_not_duplicate_the_incident_or_the_evidence`).

**Registry handling.** The registry is loaded **once per detection run**
(`_smoke_registry`), not per service. A missing or malformed registry logs a
warning and yields `None`; the smoke evaluation then reports
`insufficient_sample` and the other four rules keep working
(`test_a_broken_registry_does_not_break_the_other_rules`). A service that is
not in the registry is likewise `insufficient_sample` — no tier is guessed and
no fallback tier is invented (`test_a_service_missing_from_the_registry_is_not_evaluated`).

**Severity mapping.** The repo's `Severity` enum has no `high`/`medium`, and the
DB CHECK constraint on `incidents.severity` would reject them, so the tier maps
onto the existing vocabulary: critical tier → `Severity.ERROR`, standard tier →
`Severity.WARNING`. Both values live in `Settings`
(`detection_smoke_critical_severity`, `detection_smoke_standard_severity`), so
the numbers stay out of the code, matching how the other four rules behave.

**Correlation.** The smoke branch in `_metric_candidates` is explicit and
returns before the `db_pool` default — without it the rule would silently
attach `db_pool_used`/`db_pool_max` gauges as evidence. Only failing
observations (`value == 1`) become evidence, and the reason names the check and
the failure reason carried in the metric labels, e.g.
`smoke check 'api-health' failed at 12:01:00Z (reason=bad_status)`. The
metric-evidence limit (`detection_evidence_metric_limit`) is respected by the
existing counter. The smoke evidence window starts at `incident.started_at`
(the streak start) rather than at the detection window, so a streak that began
before the window still carries its full evidence.

**Deployment attachment.** For the smoke rule only the **last** deployment
before the streak start is attached, looked back with
`detection_deploy_regression_window_seconds` (1800 s) — the deploy-regression
lookback, not the generic 600 s one — and the reason reads
`last deployment {version} {delta} before the failed check (correlation, not causal proof)`.
The generic deployment path for the other four rules is untouched.

**Auto-resolve.** The evaluator returns `triggered=False, sufficient_sample=True`
when there is a full streak window but no failing streak, so the existing
`consecutive_clear_count` counter and `detection_auto_resolve_clears` threshold
do the work — no new lifecycle code was needed
(`test_a_pass_after_the_incident_auto_resolves_it`: incident open → one clear
run → still open → second clear run → resolved). A silent runner (no
observations at all) stays `insufficient_sample` and can never clear an
incident.

**Two known limitations, documented rather than silently accepted.**

1. *One incident per service.* A service whose check A recovered while check B
   stopped reporting can be judged clear and auto-resolve the shared incident.
   Tightening this means per-check fingerprints, which contradicts the
   one-incident-per-service contract.
2. *A stale streak keeps firing.* If the runner dies right after a failing
   streak, the tail still contains N failures inside the lookback, so the rule
   keeps triggering. A freshness bound on the newest observation would fix it
   but is a behaviour decision that was not specified.

**Not done, out of scope:** the `smoke_check_failed` branch in the mock
provider's `_cause_for_rule`, the smoke metric in the investigation summary
metrics, and the `smoke` keyword in the evidence relevance ranking. None of
them affects the detection contract; the mock provider falls back to
`unclassified_service_degradation` for the new rule id.
