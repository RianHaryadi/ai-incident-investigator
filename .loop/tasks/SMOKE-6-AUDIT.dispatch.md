# SMOKE-6-AUDIT — Read-only bad_deploy E2E + docs audit

Load FIRST via Hermes Brain MCP when available:
- `hermes-brain_hermes_skill_get(name="test-driven-development")`
- `hermes-brain_hermes_skill_get(name="database-backed-feature-development")`
If unavailable, state it in artifact.

## Goal
Read-only audit for user LANGKAH 6: `bad_deploy` scenario, alert-collector ticket webhook, auto-resolve, README/env docs. Produce exact implementation and verification map while prior code is underway.

## Allowed writes
- `.loop/tasks/SMOKE-6-AUDIT.result.md` only.

## Forbidden
- No source/test/docs/config edits, git commit/stage/stash/reset, deploy, push, DB mutation, live HTTP, secret reads/prints, or Hermes-Office access.
- Do not edit `.loop/state.md`.

## Inspect
Trace exact flow and CLI patterns in:
- `scripts/run_scenario.py`, scenario tests, Makefile.
- telemetry/deployment/detection/investigation endpoints and auth headers.
- `scripts/alert_collector.py` behavior and tests.
- compose local services/profile/network/env wiring.
- README and `.env.example` relevant sections.
- existing E2E/eval scripts and mock investigation behavior.

## Required findings
1. Exact scenario extension points and CLI contract for `bad_deploy`.
2. Ordered calls/payloads to create deployment, send consecutive failed smoke metrics, run detection, find incident/evidence, run mock investigation, observe ticket webhook in alert collector, send passing metric, rerun enough detection cycles for actual auto-resolve threshold.
3. Exact auth headers required per endpoint; use environment values without logging.
4. Cleanup/idempotency strategy that does not delete unrelated rows. Identify existing cleanup patterns.
5. How alert collector can capture ticket create and resolve updates; exact local URL from compose networking.
6. Tests feasible without depending on unfinished Step 3–5 code; define focused unit/integration cases and full real Compose probe after implementation.
7. Exact README and `.env.example` sections/variables to update once prior steps land. Keep docs short.
8. Identify assumptions that cannot be verified until Steps 3–5 exist.

## Artifact
First line exactly `STATUS: done` or `STATUS: blocked`, then:
- `SKILLS LOADED`
- `SCENARIO MAP` with file:line evidence
- `E2E VERIFICATION MAP`
- `DOC MAP`
- `RISKS / ASSUMPTIONS`
- `EVIDENCE`
Print `REPORT_READY: .loop/tasks/SMOKE-6-AUDIT.result.md`, then end turn.
