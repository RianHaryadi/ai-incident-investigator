STATUS: done

SKILLS LOADED
- test-driven-development
- database-backed-feature-development
- security-audit

FILES CHANGED
- `.env.example`
- `apps/api/app/core/config.py`
- `apps/api/app/providers/tickets/__init__.py`
- `apps/api/app/providers/tickets/base.py`
- `apps/api/app/providers/tickets/none.py`
- `apps/api/app/providers/tickets/webhook.py`
- `apps/api/app/services/alerting.py`
- `apps/api/app/services/detection.py`
- `apps/api/app/services/incidents.py`
- `apps/api/app/services/investigation.py`
- `apps/api/tests/test_production_config.py`
- `apps/api/tests/test_ticket_provider.py`
- `apps/web/src/types/api.ts`
- `infra/docker-compose.prod.yml`
- `packages/contracts/openapi/openapi.json`
- `scripts/check_prod_config.py`
- `.loop/tasks/SMOKE-5.result.md`

RED EVIDENCE
- Provider contract RED: `16 failed`; missing `app.providers.tickets` and `ticket_idempotency_key`.
- Assembly/persistence RED: `5 failed, 15 passed`; missing `build_ticket_request`, `send_ticket`, provider hook.
- Lifecycle RED: `2 failed, 20 passed`; create/update and manual resolve ticket calls absent.

GREEN EVIDENCE
- Focused + affected suite after final build: `122 passed, 1 warning`.
- Full backend after final build, alert/ticket external delivery disabled: `281 passed, 1 skipped, 1 warning`.
- Eval tests: `16 passed`.
- Held-out eval, alert/ticket external delivery disabled: 18/18 completed, 0 failed, evidence validity 1.0.
- Production checker: `OK: production compose + image checks passed`.
- Production Compose safe-placeholder config: exit 0.
- OpenAPI generated twice and byte-compared: deterministic.
- Web generated types/tests/build: `14 passed`; TypeScript + Vite build passed.
- Python compileall and `git diff --check`: passed.

ASSUMPTIONS
- Stable summary capped at 1000 characters and contains title, rule, sorted failed check names only.
- `none` skips DB assembly and network entirely in lifecycle service.
- Existing incident ticket fields justified deterministic OpenAPI/type regeneration; generated outputs now expose `ticket_id` and `ticket_url`.

NOTES
- Implemented frozen provider-neutral request/result contract, `none`/`webhook` factory, configurable verbatim auth header/value, safe error hierarchy, exact idempotency hash, linked-evidence assembly, optional completed rank-1 hypothesis, isolated best-effort persistence, and create/update/resolve hooks.
- Telegram and generic webhook payload/order unchanged; ticket runs after both. Repeated active incident sends only ticket `update`.
- Initial held-out eval accidentally inherited ambient alert variables and attempted Telegram delivery; requests failed with HTTP 404/reset/timeout. No secret value printed or read. Eval rerun with alert and ticket delivery explicitly disabled passed cleanly.
- Unrelated pre-existing modified/untracked files left untouched. No stage, commit, push, deploy, shared/prod DB, or configured ticket webhook call.

REPORT_READY: .loop/tasks/SMOKE-5.result.md
