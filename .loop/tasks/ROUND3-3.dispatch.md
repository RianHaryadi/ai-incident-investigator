TASK: Round 3 poin 3 — preserve cycle throttle timestamp

WAJIB load `test-driven-development` FIRST. Audit complete; read `.loop/tasks/ROUND3-3-AUDIT.result.md`. Branch `feat/smoke-monitoring`. Shared dirty tree; preserve unrelated files including apps/api/uv.lock. No push/deploy/external HTTP.

Owned only:
- scripts/run_smoke.py
- apps/api/tests/test_smoke_runner.py
- .loop/tasks/ROUND3-3.result.md

Exact fix:
- Rename immutable first reading to `cycle_now`; use only for heartbeat_due, heartbeat_next_at, deadman due comparison, deadman_next_at.
- Rename each service-loop reading to `service_now`; use only for service due comparison and tier next_at.
- Keep exactly 1+N clock calls and existing schedule semantics.

Strict TDD RED first: two services, fake readings [0,100,200], interval 30, heartbeat_next_at 0, deadman_next_at 150. Assert after cycle heartbeat_next_at=30, no deadman request, service due=160 and 260, exactly 3 readings consumed. Current code must fail with heartbeat=230 and deadman request.

Run focused runner tests, `make test` full green, `make build`. Commit exact owned files only; never .loop/unrelated. Message `fix: anchor smoke throttles to cycle start`. Artifact STATUS done|blocked + SKILLS / FILES / COMMIT / RED-GREEN / GATES / ASSUMPTIONS. Print REPORT_READY and end.