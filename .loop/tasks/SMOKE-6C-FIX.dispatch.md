# SMOKE-6C fix: Makefile injection-safe scenario targets + docs sync

Load `test-driven-development` first. Read `.loop/tasks/SMOKE-6-REVIEW.review.md`. Preserve current Step 6 docs/work.

OWN only:
- `Makefile`
- `README.md`
- `.env.example`
- one NEW minimal Make contract test under `apps/api/tests/test_make_scenario_targets.py`
- `.loop/tasks/SMOKE-6C-FIX.result.md`

Do not edit scripts/scenario/collector/Compose/app source/other tests/unrelated files. No git action/external HTTP/deploy/secrets/shared-prod DB/Hermes-Office.

Shared contract:
- runner supports `--collector-url`, default may read `SCENARIO_COLLECTOR_URL`; `--verify` requires it.
- local Compose service URL is `http://alert-collector:8099`.
- allowed scenario IDs currently exactly `db_pool_exhaustion` and `bad_deploy`.

Strict TDD fix review HIGH #2:
1. `SCENARIO` and `BASE_TIME` must never be inserted as raw Make recipe syntax. Export Make variables to process environment and reference shell variables only as quoted `$$SCENARIO` / `$$BASE_TIME`, or another structurally safe argv method. Do not use `eval`/shell=True.
2. Validate SCENARIO exact allowlist before runner command. Validate BASE_TIME through runner/parser or a no-shell-injection validator; semicolon, quotes, `$()`, whitespace payloads must remain one inert argv value and fail validation, never execute. Preserve optional BASE_TIME for normal scenario and mandatory guard for cleanup.
3. `bad-deploy` target starts/uses local collector safely and passes `--collector-url http://alert-collector:8099`; exact command must work with Compose network. Do not point to host/pilot. Avoid hidden destructive cleanup.
4. Regression test executes `make -n` with reviewer payloads and structurally proves no injected command can execute; also preferably run safe target parser against invalid values without requiring Docker. Mutation-quality: test must fail against current vulnerable Makefile. Do not merely assert substring absence if payload appears as quoted inert argument.
5. Docs/env match actual Settings and runner after fixes: exact smoke/ticket env; `SCENARIO_COLLECTOR_URL` if used; services.yaml mandatory body assertion, tier intervals/thresholds; bad-deploy command; cleanup leaves incident/investigation/ticket history. No claim full deploy or pilot call. Do not document insecure unsupported option.
6. Keep Make help concise and existing targets working. Run new Make tests, `make -n` safe/malicious probes, both Compose config commands if available, diff check scoped.

Artifact first line `STATUS: done|blocked`, skills/files/RED/GREEN/notes exact results. Print REPORT_READY then end.