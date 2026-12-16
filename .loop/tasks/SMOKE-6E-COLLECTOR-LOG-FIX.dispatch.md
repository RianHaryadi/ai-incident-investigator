# SMOKE-6E final collector log sanitization

Load `test-driven-development`. Read `.loop/tasks/SMOKE-6-REREVIEW.review.md` issue 3 only.

OWN only:
- `scripts/alert_collector.py`
- `apps/api/tests/test_alert_collector.py`
- append `.loop/tasks/SMOKE-6B-FIX.result.md`

Do not edit runner/Make/Compose/README/env/app source/other tests/unrelated files. No git action/external HTTP/deploy/secrets/shared-prod DB/Hermes-Office.

TDD exact fix:
1. RED real local-server test sends request path containing query marker/secret and captures collector log output. Marker must never appear in logs.
2. Minimal fix: override logging to emit method + URL path stripped with `urlsplit(self.path).path`, status optional; or disable request log. Never log query, headers, body, payload. Keep useful safe path only if trivial.
3. Preserve strict collector contract and all 26 tests.
4. Run collector test file and scoped diff check. Artifact addendum exact RED/GREEN. Print REPORT_READY, end.