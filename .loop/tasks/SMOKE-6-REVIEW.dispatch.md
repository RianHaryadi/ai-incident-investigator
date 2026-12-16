# SMOKE-6 independent review

Load `requesting-code-review` and `security-audit`. Read `.loop/tasks/SMOKE-6.dispatch.md` and `.loop/tasks/SMOKE-6.result.md`. Worker report is self-report. Review current uncommitted Step 6 diff only.

Allowed write only `.loop/tasks/SMOKE-6-REVIEW.review.md`. No source edits/git mutation/external HTTP/deploy/push/secrets/shared-prod DB/Hermes-Office. Local disposable DB/HTTP/Compose allowed.

## Scope
- `.env.example`
- `Makefile`
- `README.md`
- `apps/api/app/providers/llm/mock.py`
- `apps/api/tests/test_llm_mock.py`
- `apps/api/tests/test_alert_collector.py`
- `apps/api/tests/test_scenario_bad_deploy.py`
- `infra/docker-compose.yml`
- `scenarios/bad_deploy.yaml`
- `scripts/alert_collector.py`
- `scripts/run_scenario.py`

Ignore unrelated `.loop/state.md`, eval output, log-forwarder, investigator clients.

## Fail-closed acceptance
1. `bad_deploy` generator emits exactly deployment, N ordered failing smoke points, later pass; timezone-aware; labels/unit exact; no ground truth in payload; deterministic; db_pool behavior unchanged.
2. Scenario loader/config cannot smuggle pilot/external URL into E2E. Synthetic identity local only. Content assertion present.
3. `--verify` real CLI flow proves all named user outcomes, not merely tests around private functions: incident created, evidence contains deployment, mock investigation completed, ticket create observed at collector, recovery/auto-resolve, ticket resolve observed, same idempotency key, no duplicate create. If current CLI cannot query/validate collector events, decide whether this violates the explicit scenario contract. Test-only collector assertions are not enough if command reports success without ticket delivery.
4. Verify ordering/race: investigation background completion and ticket update; collector thread cleanup in failures; bounded timeout; useful errors; API auth headers correct and secrets not logged.
5. Ticket collector validates JSON object and safely handles malformed/oversize/path requests. Concurrent ticket POST must not corrupt JSONL under API lifecycle concurrency. `/events` must not crash when output missing/corrupt. No header/secret logs. Ticket response fields satisfy provider validation.
6. Auto-resolve window actually makes last N points clear; repeated identical detection runs align engine semantics. Settings source correct, not env-only mismatch with cached Settings. Zero/huge threshold bounded.
7. Cleanup covers deployments/metrics intended without deleting incidents; docs state limits accurately. Cleanup command can find synthetic registry.
8. Compose: API image tag makes collector runnable from clean `docker compose up`, healthcheck binary available, named volume writable as uid 10001, no accidental collector in production, API/smoke behavior unchanged. `depends_on` or build ordering must not race missing image.
9. Makefile parameterization/targets work; no shell injection from SCENARIO/BASE_TIME; cleanup guard preserved.
10. README/env names match actual Settings and Compose wiring. No invented env. `services.yaml` docs include mandatory content assertion and correct pilot/TODO facts.
11. Mock LLM rule-specific hypothesis remains deterministic and does not break held-out eval.
12. Tests must assert behavior rather than private implementation. E2E test must close collector in `finally`; failed assertion must not leak server/thread. No fixed future date lifecycle issue.
13. Static security scan added lines: secrets, traversal via `--report`/collector path, unsafe JSON/body length/memory, shell/eval/SQL.
14. Run focused old+new scenario/collector/mock tests; relevant full gate if needed; both Compose config; production checker; diff check. Attempt disposable Compose E2E if practical, especially final volume fix. Never contact pilots.

Potential concern requiring explicit verdict: worker says real Compose full scenario was not rerun after volume fix; artifact only proves direct POST. Decide blocker vs documented coverage limit based on user requirement to add E2E scenario.

Artifact first line `VERDICT: PASS|FAIL`, then `EVIDENCE / ISSUES / COVERAGE LIMITS`. Every issue severity + file:line + repro. Print REPORT_READY, end.