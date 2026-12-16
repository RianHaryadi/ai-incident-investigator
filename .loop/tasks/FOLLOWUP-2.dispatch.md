TASK: Poin 2 — critical detection latency, implementation

WAJIB load `test-driven-development` FIRST. Audit complete; read `.loop/tasks/FOLLOWUP-2-AUDIT.result.md`. Do not repeat broad audit.

Branch `feat/smoke-monitoring`. Shared dirty tree. Preserve unrelated files. No push/deploy/external HTTP.

DECISION fixed by orchestrator: smallest safe change is reduce automated scheduler default interval from 300s to 60s while keeping detection window 300s and every rule/threshold unchanged. This gives Nth committed critical failure wait <60s to next detection; incident normally <=~1 minute after failure ke-N, under ~2 minute target. Trade-off: scheduler/API/DB detection runs 12/hour instead of 2/hour = 6x load; every run still evaluates existing rules. Do NOT add runner operator credential, endpoint, auth, or trigger.

Owned files only:
- `scripts/run_scheduler.py`
- `infra/docker-compose.yml`
- `infra/docker-compose.prod.yml`
- `.env.example` only if current documented default says 300
- existing scheduler/config test file(s), minimum needed
- `.loop/tasks/FOLLOWUP-2.result.md`

Requirements:
1. TDD: add/strengthen test proving scheduler default is 60 and window stays 300; RED then implementation.
2. Update all scheduler interval fallback/default locations consistently; rule configs untouched.
3. Trace final metric-to-incident path with exact current file:line in artifact.
4. Run focused tests, `make test`, `make build`; green before commit.
5. Commit only exact owned source/test/config paths, never `.loop/*` or unrelated dirty files. Message: `feat: detect smoke incidents within two minutes`.
6. No push/deploy.

Artifact `.loop/tasks/FOLLOWUP-2.result.md`, first line `STATUS: done|blocked`; sections SKILLS LOADED / FILES CHANGED / COMMIT / PATH / LATENCY / LOAD TRADE-OFF / RED-GREEN / GATES / ASSUMPTIONS. Print REPORT_READY then end.