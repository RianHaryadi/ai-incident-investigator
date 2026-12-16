TASK: Round 2 poin 2 — throttle heartbeat dan dead-man

WAJIB load `test-driven-development` FIRST. Audit complete; read `.loop/tasks/ROUND2-2-AUDIT.result.md`. Do not repeat broad audit.

Branch `feat/smoke-monitoring`. Shared dirty tree. Preserve unrelated files. No push/deploy/external/pilot HTTP.

DECISION fixed:
- One shared setting `smoke_heartbeat_deadman_interval_seconds: int = Field(default=30, ge=1)` in Settings; SmokeRunnerSettings sources default and env override.
- Heartbeat and deadman use separate `next_at` values in one persistent cycle throttle object owned by run_forever/main-once call. Use existing injectable monotonic clock.
- t=0 both due; t=5/29 neither; t=30 both due, independent of tier due schedule.
- Heartbeat: include points only when due. Advance heartbeat_next_at only after successful metric POST containing heartbeat; failed ingest retries heartbeat next cycle.
- Deadman: still only after successful non-empty metric POST, URL nonblank, and due. After ANY deadman GET attempt (success or failure), advance deadman_next_at=t+interval to prevent 5-second outage storm. Empty URL performs no request and does not advance.
- If no check points and heartbeat not due, do not POST empty batch and do not deadman ping.
- Existing check tier schedule/rules unchanged.

Owned files only:
- apps/api/app/core/config.py
- scripts/run_smoke.py
- apps/api/tests/test_smoke_runner.py
- .env.example
- .loop/tasks/ROUND2-2.result.md

TDD tests with fake clock: setting default/env; t=0,5,29,30; heartbeat retry after metric failure; deadman failure rate-limited; independent timestamps; empty URL; no-tier-due heartbeat at 30; check-only batch may authorize due deadman. Preserve secret-safe logs and normal once/forever behavior.

Run focused runner tests, `make test` full green, `make build`. Commit exact owned product/test/config files only; never `.loop/*` or unrelated dirty files. Commit message `feat: throttle smoke liveness signals`. Artifact first line STATUS: done|blocked; sections SKILLS LOADED / FILES CHANGED / COMMIT / BEHAVIOR / RED-GREEN / GATES / ASSUMPTIONS. Print REPORT_READY and end turn.