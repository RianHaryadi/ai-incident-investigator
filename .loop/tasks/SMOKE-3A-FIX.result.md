STATUS: done

# SMOKE-3A follow-up — exact runner fixes

Two behavioural fixes to `scripts/run_smoke.py`, driven by failing tests first.
No other file was edited; no git action, no deploy.

## SKILLS LOADED

- `test-driven-development` — Hermes Brain MCP, loaded in full (v1.1.0) earlier
  in this session. Applied: one failing test per behaviour, RED verified
  before the implementation, fix the code (never the assertion).
- `security-audit` — loaded earlier in this session; the credential still
  never reaches a log line and the failure path still logs a redacted status
  only.

## FILES CHANGED

| File | Change |
|---|---|
| `scripts/run_smoke.py` | (1) `--state` default now reads `SMOKE_VERSION_STATE_PATH`, falling back to `DEFAULT_STATE_PATH`. (2) On a version change the `VersionStore` update and the immediate re-probe happen **only** when `post_deployment(...)` returned `True`. |
| `apps/api/tests/test_smoke_runner.py` | 5 new tests; the three version tests that previously shared a fixed `/tmp` path now use `tmp_path` (a shared file across tests is exactly the cross-test pollution the TDD skill warns about). |
| `.loop/tasks/SMOKE-3A-FIX.result.md` | This artifact. |

## TESTS

New tests (all RED first):

| Test | Asserts |
|---|---|
| `test_parse_args_state_default_honors_the_environment_variable` | `SMOKE_VERSION_STATE_PATH=/data/smoke-versions.json` → `parse_args([]).state == "/data/smoke-versions.json"` |
| `test_parse_args_state_default_falls_back_when_the_variable_is_unset` | variable unset → `args.state == DEFAULT_STATE_PATH` |
| `test_parse_args_explicit_state_wins_over_the_environment` | `--state /tmp/explicit.json` beats the env var |
| `test_failed_deployment_post_keeps_the_previous_version` | deployment POST rejected (503) → the POST was attempted, but `store.get(...)` is still `"1.0.0"` and no re-probe ran, so the next cycle retries |
| `test_successful_deployment_post_stores_the_new_version` | deployment POST accepted → `store.get(...) == "2.0.0"` |

Changed tests: `test_first_version_is_a_baseline_and_records_no_deployment`,
`test_version_change_records_a_deployment_and_reprobes`,
`test_unchanged_version_records_no_deployment` now use `tmp_path` instead of a
shared fixed file under `/tmp`, so they cannot see each other's state.

Prior behaviour kept: the baseline path still records no deployment, an
unchanged version still records nothing, and a successful change still posts
the deployment and re-probes immediately.

## RED EVIDENCE

```
$ docker compose -f infra/docker-compose.yml build api
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_runner.py -q
FAILED tests/test_smoke_runner.py::test_parse_args_state_default_honors_the_environment_variable
FAILED tests/test_smoke_runner.py::test_failed_deployment_post_keeps_the_previous_version
2 failed, 13 passed, 1 warning in 2.24s
```

Both failures were the missing behaviour, not a typo:
- the `--state` default ignored `SMOKE_VERSION_STATE_PATH`;
- the version store advanced to `"2.0.0"` and the re-probe ran even though the
  deployment POST had been rejected, so a failed deployment was silently lost.

## GREEN EVIDENCE

Focused, both smoke test files together:

```
$ docker compose -f infra/docker-compose.yml build api
$ docker compose -f infra/docker-compose.yml run --rm api \
    pytest tests/test_smoke_probe.py tests/test_smoke_runner.py -q
31 passed, 1 warning in 3.17s
```

Full backend suite — no regression:

```
$ docker compose -f infra/docker-compose.yml run --rm api pytest -q
219 passed, 1 warning in 69.71s (0:01:09)
```

## NOTES

- `parse_args` resolves the state path as
  `os.environ.get("SMOKE_VERSION_STATE_PATH") or DEFAULT_STATE_PATH`; an
  explicit `--state` still wins, because argparse only uses the default when
  the flag is absent.
- `handle_version` now branches on the return value of `post_deployment`. On
  failure it returns the original result, leaves the stored version untouched,
  and skips the immediate re-probe — the next cycle observes the same version
  change and retries the deployment.
- A failed deployment POST still logs only `HTTP <status>`; no header, body,
  or credential is printed.
- No scheduler, compose, config/registry, detection, alerting, README, other
  test file, `uv.lock`, or git state was touched. No live pilot URL was
  contacted.
