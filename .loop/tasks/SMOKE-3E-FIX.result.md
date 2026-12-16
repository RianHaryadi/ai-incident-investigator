STATUS: done

# SMOKE-3E — remove the duplicate heartbeat stale default

Review issue **5** (`.loop/tasks/SMOKE-3-REVIEW.review.md`): the scheduler read
the heartbeat stale threshold from a hardcoded `"900"` literal while
`apps/api/app/core/config.py:254` already defines
`smoke_heartbeat_stale_seconds: int = Field(default=900, gt=0)`. Two sources,
no cross-check.

## SKILLS LOADED

- `test-driven-development` — Hermes Brain MCP `hermes_skill_get(name="test-driven-development")`, loaded in full (v1.1.0) earlier in this session. Applied: one failing test per behaviour, RED verified before the implementation, fix the code and never the assertion.
- `security-audit` — loaded earlier in this session. Applied: the scheduler must not build the application-wide `Settings` (that would drag it through the production validator and demand a database URL, an operator key, LLM credentials and an alert destination it has no use for).

## FILES CHANGED

| File | Change |
|---|---|
| `scripts/run_scheduler.py` | New `heartbeat_stale_seconds()`: reads `SMOKE_HEARTBEAT_STALE_SECONDS` when set, otherwise falls back to `Settings.model_fields["smoke_heartbeat_stale_seconds"].default`. `main()` now calls it instead of inlining the `"900"` literal. No `Settings` instance is constructed. |
| `apps/api/tests/test_scheduler_heartbeat.py` | 3 new tests: the fallback equals the `Settings` field default, the environment variable still overrides it, and the value is readable without any application credential present. |
| `.loop/tasks/SMOKE-3E-FIX.result.md` | This artifact. |

No other file was edited. No git action, no deploy.

## RED EVIDENCE

```
$ docker compose -f infra/docker-compose.yml build api
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_scheduler_heartbeat.py -q
FAILED tests/test_scheduler_heartbeat.py::test_heartbeat_stale_seconds_falls_back_to_the_settings_default
FAILED tests/test_scheduler_heartbeat.py::test_heartbeat_stale_seconds_reads_the_environment
FAILED tests/test_scheduler_heartbeat.py::test_heartbeat_stale_seconds_does_not_need_the_application_settings
3 failed, 6 passed, 1 warning in 1.20s
```

The three failures were the missing helper (`AttributeError: module
'scripts.run_scheduler' has no attribute 'heartbeat_stale_seconds'`), not a
typo.

## GREEN EVIDENCE

Heartbeat tests:

```
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_scheduler_heartbeat.py -q
9 passed, 1 warning in 1.23s
```

Combined Step 3 test files (probe + runner + scheduler heartbeat):

```
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_probe.py tests/test_smoke_runner.py \
           tests/test_scheduler_heartbeat.py -q
44 passed, 1 warning in 4.26s
```

## NOTES

- `SMOKE_HEARTBEAT_STALE_SECONDS` remains fully supported: when it is set its
  value wins, exactly as before.
- The fallback now comes from
  `Settings.model_fields["smoke_heartbeat_stale_seconds"].default` — the same
  source-of-truth pattern `SmokeRunnerSettings` uses — so the number is
  defined once, in `app/core/config.py`.
- The scheduler reads the *field default*, it does not construct `Settings`.
  That matters: constructing it under `APP_ENV=production` would raise
  `ProductionConfigError` and demand secrets the scheduler never uses. The
  third new test pins this by deleting `DATABASE_URL`, `OPERATOR_API_KEY`,
  `LLM_*` and the alert destinations while `APP_ENV=production`, and asserting
  the helper still returns a usable threshold.
- The behavioural value is unchanged (900 by default), so the detection POST,
  the heartbeat monitor, its start-up grace, the one-alert-per-transition
  latch and the recovery rearm all behave exactly as before.
- Issue 1 from the review (the runtime user cannot write the root-owned state
  directory) remains open and is out of this scope.
