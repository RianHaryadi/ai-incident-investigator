# SMOKE-3-REVIEW — independent acceptance review

Load FIRST through Hermes Brain MCP:
- `hermes-brain_hermes_skill_get(name="requesting-code-review")`
- `hermes-brain_hermes_skill_get(name="security-audit")`
- `hermes-brain_hermes_skill_get(name="database-backed-feature-development")`

## Scope
Review current uncommitted Step 3 diff only:
- `apps/api/app/smoke/probe.py`
- `scripts/run_smoke.py`
- `scripts/run_scheduler.py`
- `apps/api/tests/test_smoke_probe.py`
- `apps/api/tests/test_smoke_runner.py`
- `apps/api/tests/test_scheduler_heartbeat.py`
- `infra/docker-compose.yml`
- `infra/docker-compose.prod.yml`
- `infra/docker/api.Dockerfile`
- `scripts/check_prod_config.py`

Read original `.loop/tasks/SMOKE-3.dispatch.md` for acceptance. Worker artifacts: `SMOKE-3A.result.md`, `SMOKE-3B.result.md`, `SMOKE-3A-FIX.result.md`, `SMOKE-3B-FIX.result.md` are self-reports only.

## Allowed writes
- `.loop/tasks/SMOKE-3-REVIEW.review.md` only.

## Forbidden
No source/test/config edits, git mutation, live pilot HTTP, deploy/push, secrets, shared/prod DB, Hermes-Office. Focused local disposable tests and image builds allowed.

## Must inspect adversarially
1. Probe exact classifications, retries, assertion semantics, metric labels/units, secret-safe logs.
2. Version state atomicity, first baseline, failed deployment retry, successful change then immediate probe.
3. Tier scheduling and heartbeat "each cycle" semantics. Determine whether only due services receiving heartbeat satisfies runner liveness; flag if scheduler can false-alert.
4. Scheduler telemetry query is actually newest result and handles timezone/malformed payload safely; alert state/cooldown; Telegram failure isolation; existing detection POST unchanged.
5. Production runtime startup: `scripts.run_smoke` exists; `Settings` construction with `APP_ENV=production` and actual smoke service environment does not fail due to missing unrelated required settings. Check least privilege: do not recommend leaking DB/LLM secrets merely to satisfy broad Settings validation if narrower config is appropriate.
6. Compose local/prod health dependency, profile/service behavior, persistent state path alignment, restart, network, keys.
7. Production checker correctly allows exact scripts and exact service set, still rejects dev assets.
8. Check worker tests for vacuous mocks and missing behavior. Run focused combined tests and `python scripts/check_prod_config.py`; runtime image import if budget permits.
9. Check `git diff --check` and no out-of-scope files included.

Stop on first decisive FAIL and write artifact; list unreviewed areas under COVERAGE LIMITS. Do not fix.

## Artifact
First line exactly `VERDICT: PASS` or `VERDICT: FAIL`, then:
- `SKILLS LOADED`
- `FILES REVIEWED`
- `EVIDENCE`
- `ISSUES` (severity + file:line + reproduction)
- `COVERAGE LIMITS`
Print `REPORT_READY: .loop/tasks/SMOKE-3-REVIEW.review.md`, end turn.
