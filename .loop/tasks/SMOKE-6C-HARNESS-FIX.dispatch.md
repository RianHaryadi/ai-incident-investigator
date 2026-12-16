# SMOKE-6C harness portability fix

Load `test-driven-development`. Exact tiny fix; no archaeology.

OWN only:
- `apps/api/tests/test_make_scenario_targets.py`
- append `.loop/tasks/SMOKE-6C-FIX.result.md`

Current defect: module-level `Path(__file__).resolve().parents[3]` raises IndexError in API image (`/app/tests/...`), so full backend fails collection. Host repo has Makefile and `make`; dev image intentionally copies neither Makefile nor make binary.

Fix requirements:
1. Discover repo root safely by walking parents and finding `Makefile`; never direct fixed parent index.
2. If no root Makefile or `shutil.which("make")` is absent, skip this module explicitly with a clear reason using pytest module-level skip. Do not pass vacuously on host: host must find repo root and execute all 7 behavior tests.
3. RED evidence already exists: container collection `IndexError: 3`. Do not mutate baseline.
4. Run host test => 7 passed. Rebuild not needed; run current API container test file => collected safely as skipped, no error. Then run container full test collection minimally (`pytest --collect-only -q`) or focused scenario+Make file. Scoped diff check.
5. Do not edit Makefile/docs/env/scripts/Compose/app/other tests. No git action, install, external HTTP, deploy, shared/prod DB, Hermes-Office.

Artifact addendum exact counts; print REPORT_READY then end.