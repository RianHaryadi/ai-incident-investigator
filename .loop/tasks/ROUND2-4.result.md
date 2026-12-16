STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.
- Read VERSIONSTORE section of `.loop/tasks/ROUND2-45-AUDIT.result.md`; no broad re-audit.

## FILES CHANGED

Committed exact owned files:
- `apps/api/app/smoke/probe.py`
- `apps/api/tests/test_smoke_probe.py`
- `apps/api/tests/test_smoke_runner.py`

Artifact only, not committed:
- `.loop/tasks/ROUND2-4.result.md`

Unrelated shared-tree files preserved.

## COMMIT

```text
a8d26c7 fix: reject non-object smoke version state
```

Commit contains exactly 3 owned source/test files. No `.loop/*` or unrelated files committed. No push/deploy.

## BEHAVIOR

- `VersionStore.load()` now checks `isinstance(decoded, dict)` immediately after successful `json.loads`.
- Valid JSON non-objects are treated as empty state:
  - list `[]`
  - `null`
  - JSON string
  - number
  - boolean
- `.items()` is never called on non-dicts.
- First observed version after non-object state is baseline only: state rewrites to normal object JSON; no `/deployments` call.
- Existing missing-file, malformed JSON, valid object load, filtering/coercion, and atomic temp-file replace behavior unchanged.

## RED-GREEN

RED parameterized unit + runner regression:

```text
AttributeError: 'list' object has no attribute 'items'
AttributeError: 'NoneType' object has no attribute 'items'
AttributeError: 'str' object has no attribute 'items'
AttributeError: 'int' object has no attribute 'items'
AttributeError: 'bool' object has no attribute 'items'
6 failed
```

A GREEN attempt exposed a test-only missing `json` import:

```text
NameError: name 'json' is not defined
5 failed, 74 passed
```

Test import fixed; production fix remained the exact 3-line type guard.

Focused final:

```text
........................................................................ [ 91%]
.......                                                                  [100%]
79 passed in 0.83s
```

Runner-level regression proves `[]` state + first version:
- zero deployment requests;
- rewritten object contains baseline version.

## GATES

First `make test` run:

```text
384 passed, 3 skipped, 1 failed, 1 warning
```

Failure was unrelated/order-dependent existing investigation evidence comparison:
`test_rerun_creates_new_row_and_preserves_history`; no owned code involved. Per instruction, reran until one complete green run.

Second `make test` run:

```text
Backend: 385 passed, 3 skipped, 1 warning in 117.10s
Frontend: 3 files passed, 14 tests passed in 2.87s
```

Warning is existing Starlette/httpx deprecation.

`make build`:

```text
Image ai-incident-investigator-api Built
exit 0
```

Scoped formatting:

```text
git diff --check -- apps/api/app/smoke/probe.py apps/api/tests/test_smoke_probe.py apps/api/tests/test_smoke_runner.py
exit 0
```

## ASSUMPTIONS

- Valid JSON object remains the only accepted on-disk state shape; unsupported value types inside object continue to be dropped by existing comprehension.
- Treating non-object state as empty intentionally overwrites it on next baseline set rather than preserving malformed shape.
- No external/pilot HTTP, shared/prod DB, push, deploy, or Hermes-Office access.
