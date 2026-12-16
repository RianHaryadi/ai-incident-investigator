# SMOKE-5 — TicketProvider + incident ticket lifecycle

Load FIRST:
- `test-driven-development`
- `database-backed-feature-development`
- `security-audit`
Read `.loop/tasks/SMOKE-5-AUDIT.result.md` as code map only. User contract below overrides audit proposals.

## Owned files
- `apps/api/app/providers/tickets/` (new package)
- `apps/api/app/services/alerting.py`
- minimal helper/service file under `apps/api/app/services/` only if request assembly cannot stay small in alerting
- `apps/api/app/core/config.py`
- `apps/api/app/services/detection.py`
- `apps/api/app/services/incidents.py`
- `apps/api/app/services/investigation.py` only if needed for hypothesis update path
- `scripts/check_prod_config.py`
- `infra/docker-compose.prod.yml` only ticket env passthrough; do not alter existing Telegram/webhook behavior
- `.env.example` ticket vars only (Step 6 will do broader docs)
- focused tests: new `apps/api/tests/test_ticket_provider.py`, plus minimal existing alerting/production-config tests if needed
- generated OpenAPI/web types only if current ticket fields from Step 1 are proven stale and regeneration is deterministic
- `.loop/tasks/SMOKE-5.result.md`

## Forbidden
Do not edit migration/model/schema ticket fields (Step 1 already committed), smoke detection semantics, runner/registry/YAML, scenario/README beyond ticket env example, unrelated tests/files, git state. No commit/stage/push/deploy/live external webhook/shared-prod DB/secrets/Hermes-Office.

## Provider contract — mirror `providers/llm/base.py`
1. `apps/api/app/providers/tickets/base.py`: runtime Protocol; frozen request/result dataclasses; error hierarchy exactly:
   - `TicketProviderError`
   - `TicketProviderTimeoutError`
   - `TicketProviderUnavailableError`
   - `TicketProviderResponseError`
   - `TicketProviderConfigurationError`
   Stable error codes, safe messages.
2. `TicketRequest` exact required data:
   - `incident_id`, `service`, `environment`, `title`, `severity`, `summary`, `failed_checks`
   - deployment object or None: `version`, `commit` from metadata, `deployed_at`, `source`
   - `investigation_hypothesis: str | None`
   - `incident_url`
   - `idempotency_key`
   Add only minimal `event` field (`create|update|resolve`) needed for lifecycle. No provider-specific fields.
3. `TicketResult`: provider, ticket_id optional, ticket_url optional. Frozen.
4. Factory `get_ticket_provider(settings)` in package `__init__.py`. Supported exact names: `none`, `webhook`. Unknown/misconfigured -> configuration error. Do NOT implement `hermes`.

## Idempotency and data assembly
5. `idempotency_key = sha256(f"{fingerprint}:{deployment_event_id or 'none'}")` exactly. Event is NOT in hash. Create/update/resolve use same key.
6. Deployment comes from latest deployment evidence already linked to this incident, greatest `deployed_at`; do not re-query a moving generic deployment window. `commit` reads metadata key `commit` when string; `source` reads metadata key `source` when string.
7. `failed_checks` comes only from linked smoke metric evidence whose `metric_name == smoke_check_failed` and value=1, unique/sorted check labels. Empty for other rules.
8. Latest completed investigation hypothesis: read newest completed investigation, rank-1 hypothesis/cause from actual model/repository shape. Pure DB read, no wait/poll. If none, request field None.
9. `summary`: stable backend-owned incident summary using current incident title/rule/linked evidence, bounded length; never raw secret/headers. `incident_url`: use new setting `TICKET_INCIDENT_BASE_URL` when configured (`{base}/incidents/{id}`); otherwise stable API-relative `/api/v1/incidents/{id}`. Do not invent external host.

## Providers
10. `none`: no network. Returns no ticket identifiers. Test monkeypatch network to explode.
11. `webhook`: POST JSON with `httpx`, explicit timeout from Settings. Payload mirrors TicketRequest and includes `event` + `idempotency_key`. Send `Idempotency-Key` header.
12. Auth follows user contract EXACTLY:
   - optional `TICKET_WEBHOOK_AUTH_HEADER`
   - optional `TICKET_WEBHOOK_AUTH_VALUE`
   Include configured header/value verbatim only when both non-empty. Half-config is configuration error. Do NOT hardcode Authorization/Bearer.
13. Response: any 2xx JSON object accepted; `ticket_id` and `ticket_url` are optional strings. Empty/invalid type -> response error. Non-2xx -> response error; timeout/transport mapped to hierarchy. Never log response body, auth value, secret-bearing URL, headers, or full payload.

## Settings / production
14. Add Settings with exact env names/defaults:
   - `TICKET_PROVIDER=none`
   - `TICKET_WEBHOOK_URL` optional
   - `TICKET_WEBHOOK_AUTH_HEADER` optional
   - `TICKET_WEBHOOK_AUTH_VALUE` optional
   - `TICKET_TIMEOUT_SECONDS=5`
   - `TICKET_INCIDENT_BASE_URL` optional
15. Production validator/checker:
   - supported provider only none/webhook;
   - webhook requires URL;
   - auth header/value either both set or both absent;
   - `none` remains legal production default;
   - error names vars only, never values.
16. Production compose passes all ticket vars to BOTH `api` and `migrate` because both construct production Settings. Defaults keep existing deploy valid (`none`). Local compose relies on root `.env`; do not add empty overriding environment entries.
17. `.env.example` documents only these ticket vars; placeholders empty, no real credential.

## Alerting and persistence
18. In `services/alerting.py`, add `send_ticket(settings, incident, ...)` following `send_webhook` spirit: provider none skips safely; all provider/config/network/DB errors caught and warning logged without secrets; return result/bool useful to caller; NEVER raise into detection/resolve/investigation.
19. Request assembly may use an explicit SQLAlchemy session argument and private helpers. Do not make providers query DB. Callers invoke only AFTER incident/investigation commit; ticket persistence is a separate transaction/session or isolated commit so provider failure can never rollback incident lifecycle.
20. On successful result, persist non-null `ticket_id` / `ticket_url` to `incidents`; preserve existing values when result field is None. Read back in test.
21. Existing Telegram + generic webhook call order/payloads remain byte-for-byte behaviorally unchanged. In `notify_incident_created`: Telegram, generic `send_webhook`, THEN ticket send. In `notify_incident_resolved`: Telegram, generic webhook, THEN ticket resolve/update with same idempotency key.
22. Repeated detection of existing active smoke incident must call ticket event `update` without adding Telegram/generic webhook behavior. Same key means downstream update, not new ticket. If ticket provider none, no-op.
23. When investigation completes, if a ticket already exists or provider supports idempotent update, send `update` after investigation commit so completed hypothesis can reach the ticket. If ticket create happens before AI, it contains None and does not wait.
24. All ticket calls best-effort. A webhook timeout/error must not block or change Telegram/generic webhook, detection result, manual resolve, auto-resolve, or investigation completion.

## TDD required
25. RED→GREEN tests at minimum:
- none provider makes zero network calls;
- factory rejects unsupported/misconfigured providers;
- webhook exact JSON/header/timeout, configurable header/value, no auth when absent;
- timeout/transport/non-2xx/bad JSON/invalid fields map safely with no secret in exception/log;
- exact stable idempotency hash, same create/update/resolve, different deployment ID changes key;
- webhook success persists ticket_url and ticket_id; None result preserves existing values;
- deployment/failed_checks/hypothesis assembly from real DB rows;
- AI absent does not wait; completed hypothesis included on update;
- ticket error does not affect existing Telegram/webhook calls or incident creation;
- manual + auto resolve send resolve same key;
- repeated incident evaluation sends update, no duplicate incident/ticket create semantics;
- production config provider none accepted, webhook requirements enforced without value leakage;
- existing alerting tests unchanged/green.
26. Build API before container tests. Run focused ticket tests, affected detection/lifecycle/operator/alerting/investigation/production config tests, full backend, eval. Run prod checker and compose config with safe placeholders. If regenerating OpenAPI/types, prove deterministic and run web tests/build.

## Artifact
First line `STATUS: done|blocked`, then `SKILLS LOADED`, `FILES CHANGED`, `RED EVIDENCE`, `GREEN EVIDENCE`, `ASSUMPTIONS`, `NOTES`. Print `REPORT_READY: .loop/tasks/SMOKE-5.result.md`, end.