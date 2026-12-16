STATUS: done

## SKILLS

- `test-driven-development` loaded first through Hermes Brain MCP.
- Read `.loop/tasks/ROUND3-4-AUDIT.result.md`; implemented exact audited design.

## FILES

Committed exact owned files:
- `apps/api/app/smoke/probe.py`
- `apps/api/tests/test_smoke_probe.py`

Artifact only, not committed:
- `.loop/tasks/ROUND3-4.result.md`

Unrelated files preserved, including untracked `apps/api/uv.lock`.

## COMMIT

```text
1238b7a fix: warn on invalid smoke version state
```

Commit contains exactly 2 owned source/test files. No `.loop/*`, lockfile, or unrelated path committed. No push/deploy.

## BEHAVIOR

- Added project logger via `get_logger(__name__)` in `app.smoke.probe`.
- Malformed JSON warning exact:
  `Smoke version state ignored: invalid JSON`.
- Valid non-dict warning exact template:
  `Smoke version state ignored: expected JSON object, got %s`.
- Type names verified for list, NoneType, str, int, bool.
- Warning never includes path, raw contents, decoded value, key/version, exception message, traceback, or byte count.
- Missing file and valid JSON object stay silent.
- `_loaded=True` preserves at-most-one warning per store instance; parameterized test performs `get()` then `set()` and asserts exactly one message.
- Baseline rewrite and atomic save unchanged.

## RED-GREEN

RED failed on intended behavior: messages absent while parsing/state behavior already passed.

```text
assert caplog.messages == [...]
E assert [] == [...]
6 failed, 1 passed, 33 deselected
```

GREEN focused probe suite:

```text
........................................                                 [100%]
40 passed in 0.33s
```

Coverage includes:
- malformed JSON exact warning and secret/path absence;
- list/null/string/number/bool exact one-warning messages despite get+set;
- missing file silent;
- valid object silent;
- existing state rewrite assertions retained.

## GATES

First `make test`:

```text
400 passed, 3 skipped, 1 failed, 1 warning
```

Unrelated/order-dependent failure: `test_repeated_run_creates_one_incident_and_identical_state` saw an extra shared DB service. No owned code changed. Reran for required complete green run.

Second `make test`:

```text
Backend: 401 passed, 3 skipped, 1 warning in 127.35s
Frontend: 3 files passed, 14 tests passed in 3.38s
```

Warning is existing Starlette/httpx deprecation.

`make build`:

```text
Image ai-incident-investigator-api Built
exit 0
```

Scoped diff check:

```text
git diff --check -- apps/api/app/smoke/probe.py apps/api/tests/test_smoke_probe.py
exit 0
```

## ASSUMPTIONS

- Python decoded type name is safe low-cardinality structural metadata; raw values remain hidden.
- Warnings are logged, not printed, so deterministic no-ingest CLI output stays clean.
- Persistently invalid state warns once per new process/store instance until baseline rewrite.
- No external/pilot HTTP, shared/prod DB, push, deploy, or Hermes-Office access.
