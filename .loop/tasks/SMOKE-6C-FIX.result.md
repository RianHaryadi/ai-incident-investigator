STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.
- Read `.loop/tasks/SMOKE-6-REVIEW.review.md`; fixed HIGH issue #2 only, preserving current Step 6 work.

## FILES CHANGED

- `Makefile`
  - Exports `SCENARIO` and `BASE_TIME` to process environment using raw Make values.
  - Recipes reference only quoted shell variables: `"$$SCENARIO"`, `"$$BASE_TIME"`.
  - Exact scenario allowlist: `db_pool_exhaustion`, `bad_deploy`.
  - Time validator uses Python argv/environment parsing, not `eval` or `shell=True`.
  - Normal `scenario` keeps optional `BASE_TIME`; cleanup and bad-deploy require it.
  - `bad-deploy` starts local `alert-collector` and passes `--collector-url http://alert-collector:8099`.
- `apps/api/tests/test_make_scenario_targets.py` (new)
  - Executes real `make -n` with semicolon, quote, whitespace, and `$()` payloads.
  - Executes validation targets without Docker to prove invalid values fail and safe value passes.
  - Verifies bad-deploy internal collector URL/start command.
- `README.md`
  - Added `SCENARIO_COLLECTOR_URL`, corrected cleanup timestamp, documented internal collector URL and retained cleanup-history limitation.
- `.env.example`
  - Added `SCENARIO_COLLECTOR_URL=http://alert-collector:8099` matching runner/Compose contract.
- `.loop/tasks/SMOKE-6C-FIX.result.md`

No script, scenario, collector, Compose, app source, existing test, unrelated dirty file, git state, or deployment changed.

## RED

Initial regression against vulnerable Makefile:

```text
6 failed
```

Verified failures included:

```text
assert result.returncode != 0          # malicious SCENARIO was accepted
assert '"$BASE_TIME"' in command       # BASE_TIME was inserted raw
assert '--collector-url http://alert-collector:8099' in result.stdout
```

Mutation quality: test executes `make -n` with reviewer payloads. Current vulnerable recipes printed payload as shell syntax; fixed recipes print quoted environment references instead.

## GREEN

New focused tests:

```text
.......                                                                  [100%]
7 passed in 0.37s
```

Manual safe/malicious probes:

```text
make -n scenario SCENARIO=db_pool_exhaustion BASE_TIME=2025-12-03T12:00:00Z  PASS
make -n scenario 'SCENARIO=db_pool_exhaustion; printf INJECTED'                REJECTED
make validate-cleanup-args SCENARIO=bad_deploy \
  'BASE_TIME=2025-12-03T12:00:00Z; printf INJECTED'                            REJECTED
make -n bad-deploy BASE_TIME=2025-12-03T12:00:00Z                              PASS
```

Dry-run bad-deploy output includes:

```text
docker compose --env-file .env -f infra/docker-compose.yml up -d alert-collector
... --base-time "$BASE_TIME" --verify --collector-url http://alert-collector:8099
```

Configuration/format gates:

```text
local docker compose config -q                 PASS
production docker compose config -q placeholders PASS
git diff --check scoped                        PASS
apps/api/uv.lock absent                        PASS
```

## NOTES

- Make allowlist is parse-time for scenario goals, stopping malicious scenario text before any recipe command.
- BASE_TIME remains one quoted argv value. Runtime validator rejects semicolon, quotes, command substitution text, whitespace payloads, missing timezone, and malformed timestamps before Docker command executes.
- No hidden cleanup added. `bad-deploy` only starts local collector then runs scenario verification.
- README still states cleanup preserves incident/investigation/ticket/service history and makes no deploy/pilot claim.
- No external HTTP, real secrets, shared/prod DB, deploy, stage, commit, push, or Hermes-Office access.

## HARNESS PORTABILITY ADDENDUM

Tiny follow-up changed only `apps/api/tests/test_make_scenario_targets.py`:

- Repository root now walks from test directory through parents and selects first directory containing `Makefile`; no fixed parent index.
- Module skips explicitly when no root Makefile or no `make` executable:
  `Make scenario contract requires repository Makefile and make executable`.
- Host does not skip: root Makefile and `make` exist, so all behavior tests execute.

RED evidence supplied by current API image baseline:

```text
IndexError: 3
ERROR collecting tests/test_make_scenario_targets.py
```

Host GREEN:

```text
.......                                                                  [100%]
7 passed in 0.32s
```

Current API image with current test file bind-mounted:

```text
1 skipped, 1 warning in 0.03s
```

Pytest exits 5 for a file containing only a module-level skip; collection is safe and has no error. Full container collection with current file bind-mounted:

```text
340 tests collected in 1.24s
```

Scoped gate:

```text
git diff --check -- apps/api/tests/test_make_scenario_targets.py  PASS
```

No rebuild, install, Makefile/docs/env/scripts/Compose/app/other-test edit, external HTTP, DB mutation, deploy, or git action.
