STATUS: done

SKILLS LOADED
- `test-driven-development` — loaded through Hermes Brain MCP.

FILES CHANGED
- `scripts/run_smoke.py`
  - `run_cycle` per-check loop now uses two separate `try` boundaries:
    - probe boundary (`_probe`): on exception, logs `smoke: probe failed service=… environment=… check=… error=<TypeName>` and omits the result (unchanged behavior, per contract item 2; no `internal_error` reason was added).
    - version boundary (`handle_version`): on exception, logs `smoke: version handling failed service=… environment=… check=… error=<TypeName>` and appends the ORIGINAL probe result to `results`, then continues with sibling checks.
  - Success path appends the returned/rechecked result (`versioned`), so a recheck performed by `handle_version` is still the reported outcome.
- `apps/api/tests/test_smoke_runner.py`
  - Strengthened `test_handle_version_exception_keeps_sibling_metrics`: the expectation changed from `["second"]` to `["first", "second"]`, because the probe result of the failing check must now survive a version-handling error.
  - Added `test_handle_version_failure_keeps_the_original_failed_probe_result`: `_probe` returns a known failed `ProbeResult` (503 / `bad_status`), `handle_version` raises a secret-bearing `ValueError`; asserts the original result object is returned, that its `smoke_check_failed` metric posts with `value == 1`, `status_code == "503"`, `reason == "bad_status"`, that the sibling check still reports, and that the log contains the check name and the exception type but not the exception message or `token=`.
- `apps/api/tests/test_smoke_probe.py` — not changed by this task.
- Unrelated dirty files (`.loop/state.md`, `eval/results/latest.json`, `apps/api/uv.lock`, `eval/tests/test_log_forwarder.py`, `packages/investigator-client-*`, `scripts/log_forwarder.py`) were left untouched.

COMMIT
- `b1452ff fix: preserve probe metrics on version errors`
- Contains only `scripts/run_smoke.py` and `apps/api/tests/test_smoke_runner.py`.
- No push, deploy, external HTTP, pilot request, secret use, shared/production DB action, or Hermes-Office access.

BEHAVIOR
- Probe raises → no result exists → check is skipped, safe log with type name only, siblings continue (unchanged).
- Probe succeeds, version handling raises → safe identifiers + exception type name are logged, the original probe result is appended so its failure/success metric still posts, siblings continue.
- Probe succeeds, version handling succeeds → the returned/rechecked result is appended.
- Neither branch logs the exception message, URL, token, body, header, or traceback; only `service`, `environment`, `check`, and `type(exc).__name__` are printed.

RED-GREEN
- RED command (after adding the tests, before the implementation change):
  `docker compose -f infra/docker-compose.yml run --rm --no-deps api python -m pytest tests/test_smoke_runner.py::test_handle_version_failure_keeps_the_original_failed_probe_result tests/test_smoke_runner.py::test_handle_version_exception_keeps_sibling_metrics -q`
- RED result: `2 failed, 1 warning in 1.13s`. Both failed with `AssertionError: assert ['second'] == ['first', 'second']` — the current single try-boundary dropped the probe result of the check whose `handle_version` raised, and the logged output was the old shared `smoke: check failed …` line.
- GREEN after splitting the boundaries: same two tests plus the whole file → `tests/test_smoke_runner.py` → `46 passed, 1 warning in 4.78s`.

GATES
- Focused runner tests: `tests/test_smoke_runner.py` → `46 passed, 1 warning in 4.78s`.
- Combined smoke tests: `tests/test_smoke_probe.py tests/test_smoke_runner.py` → `80 passed, 1 warning in 8.91s`.
- Full `make test`:
  - Backend: `392 passed, 3 skipped, 1 warning in 129.72s`.
  - Frontend: `14 passed` across 3 test files.
- `make build`: passed; API image rebuilt (`Image ai-incident-investigator-api Built`).
- Scoped `git diff --check` for the two owned files: passed (exit 0).
- Owned paths clean after commit; the commit contains exactly the two owned files.

ASSUMPTIONS
- The probe-failure branch deliberately keeps its current semantics (log + omit). No `internal_error` failure reason was introduced, since that change awaits explicit user approval (round 3 point 2).
- The version-failure branch reuses the probe result verbatim: it does not re-probe, does not alter the result, and does not touch the version state.
- Log text distinguishes the two failures (`probe failed` vs `version handling failed`) using identifiers that are already non-secret (service/environment/check names) plus the exception type name only.
- The existing probe-exception tests were preserved unchanged; only the handle_version test's expectation was updated to the new contract.
