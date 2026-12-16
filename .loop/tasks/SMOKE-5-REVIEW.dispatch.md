# SMOKE-5-REVIEW — independent TicketProvider acceptance

Load `requesting-code-review`, `database-backed-feature-development`, `security-audit` first.

Read `.loop/tasks/SMOKE-5.dispatch.md`, `.loop/tasks/SMOKE-5.result.md`, and current Step 5 diff. Worker result is self-report.

Review scope:
- `.env.example`
- `apps/api/app/core/config.py`
- `apps/api/app/providers/tickets/`
- `apps/api/app/services/{alerting,detection,incidents,investigation}.py`
- `apps/api/tests/{test_ticket_provider,test_production_config}.py`
- `infra/docker-compose.prod.yml`
- `scripts/check_prod_config.py`
- generated OpenAPI + web types only for deterministic ticket field sync

Allowed write only `.loop/tasks/SMOKE-5-REVIEW.review.md`. No source edits, git mutation, external HTTP, deploy/push, real secrets, shared/prod DB, Hermes-Office.

Adversarial acceptance:
1. Protocol/frozen dataclasses/error hierarchy exact enough; only none/webhook; no hermes.
2. Webhook exact payload/header/timeout; custom header/value both-or-none; header injection safety (reject invalid header names/values or prove httpx safely fails and best-effort catches); no secret URL/auth/body in exception/log.
3. Response handling: 2xx JSON object; optional string ticket fields; invalid empty/type rejected; no response-body leakage.
4. Exact idempotency hash and stability create/update/resolve. Latest linked deployment fixed; metadata commit/source only. Evaluate key drift if later linked evidence changes.
5. Real DB assembly: failed checks only linked value=1 smoke evidence; latest completed/rank-1 hypothesis; no wait; bounded safe summary; incident URL shape.
6. Transaction isolation: production calls occur after commit and use own session. Provider failure cannot rollback detection/manual resolve/auto-resolve/investigation. Ticket field persistence read-back. Inspect optional injected session rollback risk and whether production ever uses it.
7. Lifecycle wiring: create after Telegram+generic webhook; repeated active incident update without duplicate Telegram/webhook; manual + auto resolve; investigation completed update with hypothesis. Same key. Provider none must avoid DB assembly/network.
8. Existing Telegram/generic webhook payload/order unchanged except appended ticket. Compare diff/HEAD behavior and tests.
9. Production config/compose api+migrate passthrough; none default keeps existing deploy valid; no value leakage; local env unaffected.
10. OpenAPI/type regeneration contains only intended ticket schema drift and is deterministic; web tests/build if budget.
11. Run focused/affected tests, full backend if budget, prod checker/compose config/diff check. Fail closed. Stop on first decisive failure and write artifact.

Artifact first line `VERDICT: PASS|FAIL`, then skills/files/evidence/issues/coverage limits. Print REPORT_READY, end.