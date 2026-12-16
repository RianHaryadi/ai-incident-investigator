# SMOKE-3B — Implement heartbeat detection + compose only

Load `test-driven-development` first via Hermes Brain MCP if available. Do not repeat broad audit.

## Owned files only
- `scripts/run_scheduler.py`
- `apps/api/tests/test_scheduler_heartbeat.py` (new)
- `infra/docker-compose.yml`
- `infra/docker-compose.prod.yml`
- `.loop/tasks/SMOKE-3B.result.md`

## Forbidden
Do not edit probe/run_smoke/config/registry/detection/alerting/source outside owned files, README, other tests, git state, deploy/push, secrets, or Hermes-Office.

## Exact requirements
1. TDD RED then GREEN for stale/missing smoke heartbeat check.
2. Existing scheduler detection POST behavior unchanged.
3. Once per scheduler cycle, query actual telemetry metric endpoint contract for newest `smoke_runner_heartbeat`. If missing/stale beyond existing `settings.smoke_heartbeat_stale_seconds`, log warning and call existing `app.services.alerting.send_telegram`; best-effort, catch-all, never stops detection loop.
4. Prevent spam: alert once on healthy→stale/missing transition; recovery resets state so future stop can alert again.
5. Do not log ingest/operator/Telegram secrets or auth headers.
6. Compose: add `smoke` service both files, command `python -m scripts.run_smoke`, `depends_on api: condition: service_healthy`, persistent named volume for version state. Add local API healthcheck if absent. Local follows root `.env` via `env_file`; production explicitly requires `INGEST_API_KEY` and carries needed operator key only if actual deployment endpoint requires it. Do not modify Telegram/webhook behavior.
7. Runner implementation may be absent while this slice runs; compose config syntax still testable. Do not create a stub.
8. Run focused scheduler heartbeat test. Validate local compose config; validate production compose with safe placeholders only, never real secrets. No deploy.
9. No commit/stage.

Use imports that are available inside API image. Do not add dependency.

## Artifact
First line `STATUS: done` or `STATUS: blocked`; then `SKILLS LOADED`, `FILES CHANGED`, `RED EVIDENCE`, `GREEN EVIDENCE`, `NOTES`. Print `REPORT_READY: .loop/tasks/SMOKE-3B.result.md`, end turn.
