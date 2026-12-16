STATUS: done

SKILLS LOADED
- `test-driven-development` — loaded through Hermes Brain MCP.
- `systematic-debugging` — loaded through Hermes Brain MCP.

FILES CHANGED
- `apps/api/app/smoke/probe.py`
  - Extracts `version_json_path` best-effort before status/body assertions.
  - Every response-derived `ProbeResult` carries extracted version, including `bad_status`, `bad_redirect`, and `assertion_failed`.
  - Transport and timeout results keep `version=None`.
- `apps/api/tests/test_smoke_probe.py`
  - Added bad-status version extraction test.
  - Added assertion-failed version extraction test.
  - Added non-JSON and missing-path no-version tests.
- `apps/api/tests/test_smoke_runner.py`
  - Added failed bad-status response → deployment → immediate recheck test.
  - Added failed assertion response → deployment → immediate recheck test.
  - Added first failed response baseline test.
  - Added failed response without version no-state-touch test.
- `scripts/run_smoke.py`
  - Unchanged. Existing `run_cycle` already routes failed results with `version` through `handle_version`.

COMMIT
- `fa93288 fix: track versions from failed smoke responses`
- Commit contains only owned product/test files.
- No push, deploy, pilot request, secret use, shared/prod DB action, or Hermes-Office access.

BEHAVIOR
- Response body version extraction occurs before classification.
- `503 + {"version":"2.0.0"}` with prior `1.0.0` posts exactly one deployment, stores `2.0.0`, immediately re-probes, and returns recheck result.
- `200 + assertion failure + {"version":"2.0.0"}` follows same deployment/recheck path.
- First failed response with version establishes baseline only; no deployment POST.
- Non-JSON failed response produces no version and does not touch version state.
- Failed response without configured `version_json_path` produces no version and does not touch state.
- Deployment failure behavior unchanged: state remains previous version for retry.

RED-GREEN
- RED command after adding required tests, before implementation:
  `docker compose -f infra/docker-compose.yml run --rm --no-deps api python -m pytest tests/test_smoke_probe.py::test_probe_reads_the_version_before_bad_status_classification tests/test_smoke_probe.py::test_probe_reads_the_version_before_assertion_failure_classification -q`
- RED result: `2 failed, 1 warning`; both failed because `ProbeResult.version` was `None` for response-derived failures.
- GREEN focused command after minimal implementation:
  `docker compose -f infra/docker-compose.yml run --rm --no-deps api python -m pytest tests/test_smoke_probe.py::test_probe_reads_the_version_before_bad_status_classification tests/test_smoke_probe.py::test_probe_reads_the_version_before_assertion_failure_classification tests/test_smoke_runner.py::test_failed_bad_status_version_posts_deployment_and_rechecks tests/test_smoke_runner.py::test_failed_assertion_version_posts_deployment_and_rechecks -q`
- GREEN result: `4 passed, 1 warning in 1.03s`.

GATES
- Combined smoke tests:
  `tests/test_smoke_probe.py tests/test_smoke_runner.py` → `64 passed, 1 warning in 5.70s`.
- Full `make test`:
  - Backend: `376 passed, 3 skipped, 1 warning in 120.00s`.
  - Frontend: `14 passed` across 3 test files.
- `make build`: passed; API image rebuilt and frontend build completed by Make target.
- Scoped `git diff --check` for owned files: passed.
- Owned paths clean after commit.

ASSUMPTIONS
- Version extraction remains best-effort: only configured `version_json_path` is read; malformed/non-JSON response bodies yield `None`.
- Deployment version state advances only after accepted deployment POST, as existing `handle_version` contract requires.
- Immediate recheck uses existing `run_cycle` callback and does not wait for tier interval.
- Existing warnings are unrelated Starlette/httpx deprecation warnings; no new failure introduced.
