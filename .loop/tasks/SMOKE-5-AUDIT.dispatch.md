# SMOKE-5-AUDIT — Read-only TicketProvider audit

Load FIRST via Hermes Brain MCP when available:
- `hermes-brain_hermes_skill_get(name="test-driven-development")`
- `hermes-brain_hermes_skill_get(name="database-backed-feature-development")`
- `hermes-brain_hermes_skill_get(name="security-audit")`
If unavailable, state it in artifact.

## Goal
Read-only audit for user LANGKAH 5 (TicketProvider). Produce exact implementation map now. Migration 0005 already landed as commit `3c02553`.

## Allowed writes
- `.loop/tasks/SMOKE-5-AUDIT.result.md` only.

## Forbidden
- No source/test/config edits, git commit/stage/stash/reset, deploy, push, DB mutation, external HTTP, secret reads/prints, or Hermes-Office access.
- Do not edit `.loop/state.md`.

## Inspect
Trace exact patterns and call sites in:
- `apps/api/app/providers/llm/` contract/factory/providers/errors/tests.
- `apps/api/app/services/alerting.py`, all callers, transaction/session lifecycle.
- Incident, evidence, deployment, investigation models/repositories/services.
- Settings and `scripts/check_prod_config.py` pattern.
- migration/model/schema ticket fields from `3c02553`.
- existing alerting and lifecycle tests.

## Required findings
1. Exact files/symbols for `providers/tickets/`: Protocol, frozen request/result dataclasses, factory, errors, none/webhook provider.
2. Minimal Settings fields and production config validation according to actual pattern.
3. Exact webhook JSON/auth/timeout behavior and safe error mapping; no secrets in logs.
4. Exact place and transaction-safe method to save returned `ticket_id`/`ticket_url` without breaking detection after commit.
5. Build `TicketRequest` from actual Incident/evidence/deployment/investigation shapes. Determine how latest deployment and optional completed AI hypothesis are retrieved without waiting.
6. Stable idempotency key exact inputs: `sha256(f"{fingerprint}:{deployment_event_id or 'none'}")`; same key on resolve.
7. Clarify create/update/resolve event representation in request or provider payload using minimum contract consistent with user spec.
8. Ensure `none` invokes no network; provider failures never affect Telegram/generic webhook.
9. TDD test map: none; webhook success persists URL; webhook error isolation; stable key; resolve same key; existing Telegram/webhook behavior unchanged.
10. List exact callers whose signatures must change and any backward compatibility risks.

## Artifact
First line exactly `STATUS: done` or `STATUS: blocked`, then:
- `SKILLS LOADED`
- `IMPLEMENTATION MAP` with file:line evidence
- `DATA / TRANSACTION FLOW`
- `TEST MAP`
- `RISKS / ASSUMPTIONS`
- `EVIDENCE`
Print `REPORT_READY: .loop/tasks/SMOKE-5-AUDIT.result.md`, then end turn.
