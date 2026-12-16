STATUS: done

## ROOT CAUSE

Loaded first:
- `systematic-debugging`
- `test-driven-development`

Exact reproduction in normal API test harness:

```bash
docker compose ... run --rm api python -m pytest \
  tests/test_smoke_probe.py -k 'version_store_warns or valid_non_object' -q
```

Result before fix:

```text
6 failed
caplog.messages == []
```

Root cause proven:
- Session autouse fixture runs Alembic migration before tests: `apps/api/tests/conftest.py:83-90`.
- Alembic environment calls `logging.config.fileConfig(alembic.ini)`: `apps/api/migrations/env.py:18-21`.
- Python `fileConfig` defaults `disable_existing_loggers=True`.
- `alembic.ini` names only root/sqlalchemy/alembic loggers, so already-imported `app.smoke.probe` becomes `logger.disabled=True`.
- Direct probe showed:

```text
before False True 0
other fileConfig
after True True 0
```

This is test harness global-state leakage, not production warning logic. `caplog.at_level` changes level but does not clear `logger.disabled`, so warnings remained absent.

## FILES

Amended commit contains exact proven scope:
- `apps/api/app/smoke/probe.py`
- `apps/api/tests/test_smoke_probe.py`
- `apps/api/tests/conftest.py` — exact fixture that runs Alembic and owns logging side effect.

Fix:
- New per-test autouse fixture iterates existing `app.*` logger objects and resets only `disabled=False`.
- It runs after session migration setup and before each test, so later migration tests that call Alembic again cannot poison subsequent tests.
- It does not alter logger handlers, propagation, levels, or production source.
- Global mutation is restored at the owner boundary, not hidden by weaker caplog assertions.

Artifact only:
- `.loop/tasks/ROUND3-4-FIX.result.md`

## AMENDED COMMIT

Old local unpushed HEAD:

```text
1238b7a fix: warn on invalid smoke version state
```

Amended single point commit:

```text
dd45de5 fix: warn on invalid smoke version state
```

Message unchanged. No second commit. No earlier commit touched. Exact 3 owned/proven files only. No `.loop/*` committed. No push/deploy.

## RED-GREEN

RED normal harness:

```text
6 failed, 34 deselected, 1 warning
```

All six exact warning tests failed because logger was disabled after Alembic.

Focused GREEN after fixture fix:

```text
........................................                                 [100%]
40 passed, 1 warning in 3.54s
```

This run used normal migrated DB fixture order, not `--noconftest`.

An attempted in-test `fileConfig` regression proved a second fact: `fileConfig` replaces pytest's root capture handler, so even re-enabling logger prints to Alembic stderr instead of `caplog`. That test was removed; owner-fixture ordered reproduction is the correct regression seam.

## GATES

First full run after session-only restoration attempt failed:

```text
6 warning failures + 1 DB setup error
```

Reason: later migration test re-ran `fileConfig` after session fixture. Session-only restoration could not protect subsequent tests. Fix moved restoration to per-test autouse fixture.

Final `make test`:

```text
Backend: 403 passed, 3 skipped, 1 warning in 124.44s
Frontend: 3 files passed, 14 tests passed in 2.91s
```

Warning is existing Starlette/httpx deprecation.

Final `make build`:

```text
Image ai-incident-investigator-api Built
exit 0
```

Scoped diff check:

```text
git diff --check -- apps/api/app/smoke/probe.py apps/api/tests/test_smoke_probe.py apps/api/tests/conftest.py
exit 0
```

Owned status clean after amend.
