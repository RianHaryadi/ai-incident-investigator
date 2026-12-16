# SMOKE-3D — fix production startup + heartbeat semantics

Read only issue 2, 3, 4, 6 in `.loop/tasks/SMOKE-3-REVIEW.review.md`. No broad audit.
Load `test-driven-development` first via Hermes Brain MCP if available.

## Owned files only
- `scripts/run_smoke.py`
- `apps/api/app/smoke/probe.py`
- `scripts/run_scheduler.py`
- `apps/api/tests/test_smoke_runner.py`
- `apps/api/tests/test_smoke_probe.py`
- `apps/api/tests/test_scheduler_heartbeat.py`
- `.loop/tasks/SMOKE-3D-FIX.result.md`

## Exact fixes, TDD
1. Production smoke runner must start with only its required boundary config: registry path, retry settings, tier intervals, ingest key, API/state env. Do NOT pass or require DATABASE_URL, OPERATOR_API_KEY, LLM_*, Telegram, generic webhook. Keep defaults sourced from existing `Settings` definitions; avoid duplicating policy constants. A narrow runner settings loader or explicit construction is acceptable. Add test with `APP_ENV=production` and unrelated vars absent.
2. Emit `smoke_runner_heartbeat` every runner loop/cycle independent of whether services are due. Registry guarantees at least one service; emit heartbeat for registry services before due filtering, or one stable runner identity. Pin exact behavior in test so a no-service-due cycle still posts heartbeat and no check metrics.
3. Scheduler startup grace: missing heartbeat must not Telegram-alert until stale threshold has elapsed since monitor creation (unless stale recorded point exists). Keep one alert per unhealthy transition and recovery rearm. No extra time-based cooldown required beyond transition latch.
4. Catch `httpx.InvalidURL` and classify as `connect_error` so malformed boundary data cannot abort whole cycle. Add test.
5. Preserve existing detection POST, secret-safe logs, version behavior. Focused tests then combined Step 3 tests. No compose/Docker/config edits, no git action, no deploy/live pilot URLs.

Artifact first line `STATUS: done|blocked`, then files, RED, GREEN, production startup proof, notes. Print REPORT_READY and end.