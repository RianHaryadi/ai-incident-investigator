STATUS: done

SKILLS LOADED
- test-driven-development
- systematic-debugging

FILES CHANGED
- `apps/api/tests/test_smoke_runner.py` — added corrupt-state regression; strengthened empty, same, and changed version tests with deployment-count and persisted-JSON assertions.
- Production implementation unchanged; current behavior already met contract.

COMMIT
- `45735fd test: lock smoke version baseline behavior`
- Commit contains only `apps/api/tests/test_smoke_runner.py`.

CURRENT FLOW
- `apps/api/app/smoke/probe.py:347-365`: `VersionStore.load()` reads JSON; missing or invalid JSON becomes empty state.
- `apps/api/app/smoke/probe.py:367-374`: `get()` loads then reads keyed version; `set()` loads, updates, and saves.
- `apps/api/app/smoke/probe.py:376-383`: `save()` writes sorted valid JSON to sibling `.tmp`, then atomically replaces state path.
- `scripts/run_smoke.py:225-230`: no observed version does nothing; absent previous version writes baseline and returns without deployment post.
- `scripts/run_smoke.py:231-246`: same version returns; changed version posts deployment and advances state only after accepted post.

RED/GREEN
- Missing corrupt-state regression added after flow audit. It passed on first focused container run because implementation already satisfied contract, as brief permits; no artificial production change made.
- Focused: `make test-api-file FILE=tests/test_smoke_runner.py` — 19 passed, 1 warning.
- Initial host `pytest -q apps/api/tests/test_smoke_runner.py` unavailable: active Hermes Python lacked pytest. Container gate used after required image rebuild.

GATES
- Pre-test image rebuild: `make build` — passed.
- Focused smoke runner: 19 passed, 1 warning.
- `make test`: final run passed — API 347 passed, 3 skipped, 1 warning; web 3 files passed, 14 tests passed.
- Two earlier full-suite runs exposed unrelated order-dependent flakes: `tests/test_detection.py::test_new_data_increments_occurrence_and_never_lowers_severity`, then `tests/test_investigation.py::test_rerun_creates_new_row_and_preserves_history`. Detection test passed alone; unchanged final full rerun passed.
- Final `make build` — passed.
- `git diff --check -- apps/api/tests/test_smoke_runner.py` — passed.
- Scoped diff before commit: only owned test file, 48 insertions and 2 deletions.

NOTES
- No push, deploy, external/pilot HTTP, shared/prod DB, secrets, or unrelated dirty-tree edits.
- Existing unrelated dirty and untracked files preserved.

REPORT_READY
