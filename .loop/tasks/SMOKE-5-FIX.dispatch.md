# SMOKE-5-FIX — freeze deployment identity for ticket idempotency

Load `test-driven-development` first. Read `.loop/tasks/SMOKE-5-REVIEW.review.md` once. Preserve current Step 5 diff.

## Owned files
- `apps/api/app/services/detection.py`
- `apps/api/app/services/correlation.py`
- `apps/api/app/services/alerting.py` only if needed
- `apps/api/tests/test_ticket_provider.py`
- minimal existing smoke detection test only if correlation regression belongs there
- `.loop/tasks/SMOKE-5-FIX.result.md`

## Exact fix
1. Freeze smoke incident deployment evidence at incident creation. `_persist_incident` already knows `created`; thread a minimal flag into `correlate_evidence` so smoke deployment evidence is queried/added only during the creation correlation call. Repeated evaluations may still add exact new metric/log evidence, but must never add/replace deployment evidence for that incident. Existing four rules keep prior behavior.
2. If no deployment exists at creation, deployment evidence remains absent forever for that incident; idempotency key stays `sha256(f"{fingerprint}:none")`. Do not add column/migration or overload ticket_id/url.
3. `build_ticket_request` continues choosing greatest `deployed_at` among already-linked deployment evidence, as user contract requires; since smoke evidence is frozen after create, identity cannot drift.
4. TDD regression must reproduce reviewer scenario with real DB flow:
   - create smoke incident with linked deployment A and capture create request/key;
   - ingest/backfill deployment B newer than A but still before incident.started_at;
   - add new failing smoke point and rerun detection so incident updates;
   - assert B is NOT linked, update request deployment/key still A/same create key;
   - resolve/update request key remains same.
5. Separate regression: create incident with no deployment, add eligible late deployment, update/resolve remains deployment None/key `...:none`.
6. Verify existing Step4 deployment test and existing four-rule correlation suites remain green.
7. Run focused ticket + smoke detection, affected detection/lifecycle/investigation/production tests, full backend, eval, diff check. No source outside ownership, git action, deploy/push/external HTTP/secrets/shared-prod DB/Hermes-Office.

Artifact first line `STATUS: done|blocked`, then files/RED/GREEN/notes. Print REPORT_READY, end.