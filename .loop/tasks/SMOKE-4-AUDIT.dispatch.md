# SMOKE-4-AUDIT — Read-only detection rule audit

Load FIRST via Hermes Brain MCP when available:
- `hermes-brain_hermes_skill_get(name="test-driven-development")`
- `hermes-brain_hermes_skill_get(name="database-backed-feature-development")`
If unavailable, state it in artifact.

## Goal
Read-only audit for user LANGKAH 4 (`smoke_check_failed` detection). Produce exact implementation map now while SMOKE-3 worker edits disjoint files.

## Allowed writes
- `.loop/tasks/SMOKE-4-AUDIT.result.md` only.

## Forbidden
- No source/test/config edits, git commit/stage/stash/reset, deploy, push, DB mutation, live HTTP, secret reads/prints, or Hermes-Office access.
- Do not edit `.loop/state.md`.

## Inspect
Trace exact definitions and call sites in:
- `apps/api/app/services/detection.py` entire evaluation, persistence, fingerprint, alert queue, auto-resolve flow.
- `apps/api/app/repositories/detection.py` metric/deployment/evidence queries.
- models and schemas for IncidentEvidence/Deployment/MetricPoint.
- registry tier contract and Settings thresholds from commit `a4c2e48`.
- tests for new rules, lifecycle, duplicate prevention, evidence.

## Required findings
1. Exact functions/files/line ranges to change for constant, title, evaluator, evaluation tuple, summary/evidence aggregation.
2. How to get tier from registry without inventing duplicate config; behavior if service absent from YAML.
3. Exact point-order/streak algorithm ensuring last N per `(service, check)` are failures and a success breaks streak.
4. How several failed checks create one incident/fingerprint and all check evidence appears.
5. Deployment attachment path using existing deploy-regression lookback and `relevance_reason="deploy terakhir sebelum check gagal"` equivalent.
6. Severity mapping to existing enum (`critical tier = high`, `standard = medium`) based on actual enum values; report mismatch if vocabulary differs.
7. Auto-resolve path proof for this rule.
8. TDD test cases/fixtures and exact focused commands. Identify old pinned rule-count assertions needing update.
9. Risks or ambiguity. No guessing.

## Artifact
First line exactly `STATUS: done` or `STATUS: blocked`, then:
- `SKILLS LOADED`
- `IMPLEMENTATION MAP` with file:line evidence
- `TEST MAP`
- `RISKS / ASSUMPTIONS`
- `EVIDENCE`
Print `REPORT_READY: .loop/tasks/SMOKE-4-AUDIT.result.md`, then end turn.
