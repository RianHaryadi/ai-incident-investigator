# SMOKE-3 — Runner, metrics, version polling, heartbeat

## Skill prerequisite
Load these Hermes skills FIRST through Hermes Brain MCP when available:
1. `hermes-brain_hermes_skill_get(name="test-driven-development")`
2. `hermes-brain_hermes_skill_get(name="database-backed-feature-development")`
If MCP is unavailable, state that in result and follow embedded RED→GREEN and DB-boundary rules below. Result artifact must name skills loaded.

## Goal
Complete user LANGKAH 3 only. Existing untracked `apps/api/app/smoke/probe.py` is partial work: inspect and continue it, do not delete/rewrite blindly.

## Owned files (only these source/test files may be edited)
- `apps/api/app/smoke/probe.py`
- `scripts/run_smoke.py` (new)
- `scripts/run_scheduler.py`
- `apps/api/tests/test_smoke_probe.py` (new; may choose one additional `test_smoke_runner.py` only if separation is necessary)
- `infra/docker-compose.yml`
- `infra/docker-compose.prod.yml`
- `.loop/tasks/SMOKE-3.result.md`

## Forbidden
- Do not edit detection, ticket provider, alerting module, README, migrations, registry/config, unrelated untracked files, `.env`, eval results, Hermes-Office.
- Do not commit, push, deploy, migrate shared/prod DB, print secrets, or run live pilot URLs.
- Do not stage anything.

## Existing contracts
- Registry and Settings landed in commit `a4c2e48`; use `app.smoke.registry` and existing `smoke_*` settings, no duplicate config.
- Follow loop/catch-all style in `scripts/run_scheduler.py`.
- Ingest endpoint and deployment endpoint already exist. Use header `X-Ingest-Key` from `INGEST_API_KEY`; operator-protected deployment POST also needs existing `OPERATOR_API_KEY` when configured.
- Runner must never log headers or secret values.
- Tier schedule: critical 60s default, standard 300s default, from Settings. One loop may track per-service due times; do not hardcode policy values.

## Acceptance
1. Strict TDD: add focused failing test first, run it and record expected RED, then minimal implementation and GREEN.
2. Per check HTTP via `httpx`; timeout and redirects from check config; initial attempt plus 2 retries by default with short configured delay; measured duration.
3. Emit ingest batch metrics:
   - `smoke_check_failed`: 1 fail / 0 pass, unit `boolean`, labels include `check`, `status_code`, `duration_ms`, `reason`.
   - `smoke_check_duration_ms`.
   - `smoke_runner_heartbeat` each cycle.
4. Failure reason closed set: `timeout`, `connect_error`, `bad_status`, `assertion_failed`, `bad_redirect`. Redirect while `follow_redirects=false` must classify `bad_redirect` before generic status mismatch.
5. Tests use `httpx.MockTransport`: pass, wrong status, HTML 200 assertion fail, timeout, redirect; verify retries and no secret in log where practical.
6. Version state uses small persistent JSON file with atomic replacement. On observed version change, POST deployment with timezone-aware now and metadata `{source: smoke-runner, previous_version: ...}`, then immediate re-probe without waiting interval. First observation establishes baseline and must not fabricate a deployment unless existing repo contract clearly says otherwise.
7. Runner catch-all never exits loop. Failed ingest/deployment calls log redacted error only.
8. Heartbeat stop detection lives in existing scheduler: at minimum stale/missing heartbeat logs warning and sends Telegram through existing `app.services.alerting.send_telegram`; best-effort and never breaks detection scheduler. Use telemetry query API contract from code, not guessed URL/shape. Avoid alert spam with state transition/cooldown in-process.
9. Add `smoke` service to both compose files. `depends_on api: condition: service_healthy`; add local API healthcheck if missing. Production requires keys consistently, local remains compatible with `.env` pattern. Persist version state with named volume or bind-safe path.
10. Scoped gate: rebuild API image because Compose does not mount source, then run focused smoke tests and existing scheduler/alerting tests affected. `docker compose ... config -q` both local and prod with safe placeholder environment values. No full-suite commit yet.
11. No changes outside owned files. Do not alter current Telegram/webhook behavior.

## Artifact
Write `.loop/tasks/SMOKE-3.result.md` with literal first line `STATUS: done` or `STATUS: blocked`, then:
- `SKILLS LOADED`
- `FILES CHANGED`
- `SUMMARY`
- `RED EVIDENCE`
- `GREEN EVIDENCE`
- `NOTES`
Print `REPORT_READY: .loop/tasks/SMOKE-3.result.md`, then end turn.
