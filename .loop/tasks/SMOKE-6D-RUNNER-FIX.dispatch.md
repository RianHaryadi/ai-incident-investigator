# SMOKE-6D final runner fail-closed fix

Load `test-driven-development`. Read `.loop/tasks/SMOKE-6-REREVIEW.review.md` issue 2 only.

OWN only:
- `scripts/run_scenario.py`
- `apps/api/tests/test_scenario_bad_deploy.py`
- `.loop/tasks/SMOKE-6D-RUNNER-FIX.result.md`

Do not edit Make/Compose/README/env/collector/app source/other tests/unrelated files. No git action/external HTTP/deploy/secrets/shared-prod DB/Hermes-Office.

TDD exact fix:
1. Add RED test using `httpx.MockTransport`: `GET /events` returns otherwise-valid create+resolve body and header `X-Skipped-Events: 1`; `_collector_events` or verifier must raise `ScenarioError` naming corrupt/skipped events.
2. Header absent means 0 for compatibility. Header must be base-10 integer >=0; malformed, negative, or nonzero all fail closed. Do not trust body if header signals corruption.
3. Preserve current status/body/schema/event cap and lifecycle checks. No abstraction.
4. Run focused scenario tests and scoped diff check. Artifact first line `STATUS: done|blocked`, exact RED/GREEN. Print REPORT_READY, end.