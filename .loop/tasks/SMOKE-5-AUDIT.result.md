STATUS: done

# SMOKE-5-AUDIT — TicketProvider (LANGKAH 5) read-only implementation map

Read-only audit. No source/test/config file was touched; the only write is this
artifact. No git command mutated state, no DB was touched, no network call was
made, no secret was read or printed.

## SKILLS LOADED

| Skill | Source | Result |
|---|---|---|
| `test-driven-development` | Hermes Brain MCP `hermes_skill_get` | Loaded in full (v1.1.0). Applied: RED-first test map, one behaviour per test, mutation-proof assertions, module-level singleton warning (the `get_settings()` lru_cache is a real leak vector — see TEST MAP). |
| `database-backed-feature-development` | Hermes Brain MCP `hermes_skill_get` | Loaded, but the body exceeded the MCP inline limit (106 519 chars) and was persisted to `…/tool-results/mcp-hermes-brain-hermes_skill_get-1796228617252-flazb8.txt`. Read the audit-report-shape section from that file; used its "audit-only, file:method evidence, no mutation" rule. |
| `security-audit` | Hermes Brain MCP `hermes_skill_get` | Loaded in full (v1.1.0). Applied: no secret values in logs or error messages, no PASS without file:line evidence, read-only discipline. |

MCP was available — no fallback needed.

---

## IMPLEMENTATION MAP

All paths are repo-relative. Evidence is `file:line`.

### 1. New provider package `apps/api/app/providers/tickets/`

Mirror the existing LLM provider package exactly — same layering, same naming,
same factory style. Precedent: `apps/api/app/providers/llm/{__init__,base,mock,openai_compatible}.py`.

| File | Symbol | Precedent (file:line) | Purpose |
|---|---|---|---|
| `apps/api/app/providers/tickets/base.py` | `TicketRequest` (frozen dataclass) | `providers/llm/base.py:64-86` (`InvestigationRequest`, `@dataclass(frozen=True)`, `field(default_factory=dict)` for mutable defaults) | Everything a ticket provider may see. Pure data, no DB, no secrets. |
| | `TicketResult` (frozen dataclass) | `providers/llm/base.py:89-96` (`InvestigationResult`) | `ticket_id: str \| None`, `ticket_url: str \| None`, `provider: str`, `idempotency_key: str`. |
| | `TicketProvider` (Protocol, `@runtime_checkable`) | `providers/llm/base.py:99-107` | `name: str` + **one** method `submit(request: TicketRequest) -> TicketResult`. Single method keeps the event in the payload (`request.event`), so create/update/resolve share one code path. |
| | `TicketError` / `TicketTimeoutError` / `TicketUnavailableError` / `TicketResponseError` / `TicketConfigurationError` | `providers/llm/base.py:110-134` | Same base-class-plus-`code` pattern; codes `TICKET_ERROR`, `TICKET_TIMEOUT`, `TICKET_PROVIDER_UNAVAILABLE`, `TICKET_PROVIDER_ERROR`, `TICKET_PROVIDER_UNSUPPORTED`. Codes are stable strings, never messages with values. |
| `apps/api/app/providers/tickets/none.py` | `NoneTicketProvider` | `providers/llm/mock.py:172-200` (`MockInvestigationProvider`, "performs no I/O and never reads the network") | Default provider. `submit()` returns `TicketResult(ticket_id=None, ticket_url=None, provider="none", …)` **without any network call** (requirement 8). |
| `apps/api/app/providers/tickets/webhook.py` | `WebhookTicketProvider` | `providers/llm/openai_compatible.py:27-107` | The only networked provider. `httpx` is already a dependency (`apps/api/pyproject.toml:19`). |
| `apps/api/app/providers/tickets/__init__.py` | `get_ticket_provider(settings)` | `providers/llm/__init__.py:47-64` | Factory, no I/O at build time. Raises `TicketConfigurationError` for an unknown provider name. Re-exports the public names like `providers/llm/__init__.py:28-44`. |

### 2. Settings + production validation

| Change | Location | Precedent |
|---|---|---|
| New block `# --- Ticket provider (LANGKAH 5) ---` with 4 fields: `ticket_provider: str = "none"`, `ticket_webhook_url: str \| None = None`, `ticket_webhook_token: str \| None = None`, `ticket_timeout_seconds: float = Field(default=5.0, gt=0)` | `apps/api/app/core/config.py`, insert after the alerting block (`:211-215`) and before the LLM block (`:223-238`) | Alerting block `config.py:211-215`; LLM block `config.py:223-238`. |
| Production checks in `_production_config_problems()` | `apps/api/app/core/config.py:90-139` (append after the Telegram/webhook checks at `:125-137`) | Same function that already appends `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` (`:112-123`) and `ALERT_*` (`:125-137`). Returns **env var names only**; the message never carries values (`config.py:90-93`, `ProductionConfigError` at `:75-87`). |
| `Settings._enforce_production_safety` needs **no change** — it already calls `_production_config_problems` for `app_env == production` | `apps/api/app/core/config.py:256-271` | — |

Exact production rules to add (names only):

- `ticket_provider` not in `{"none", "webhook"}` → append `"TICKET_PROVIDER"`.
- `ticket_provider == "webhook"` and `ticket_webhook_url` empty → append `"TICKET_WEBHOOK_URL"`.
- `ticket_provider == "webhook"` and `ticket_webhook_token` empty → append `"TICKET_WEBHOOK_TOKEN"`.
- `ticket_provider == "none"` → **no** production error. Unlike `mock` for the LLM (banned in production at `config.py:31`, `:112-114`), `"none"` is an explicit opt-out, not a fake implementation. It must stay legal in production or every existing deployment breaks.

Production env plumbing (both services build production `Settings`, so both need the vars):

- `infra/docker-compose.prod.yml` — add `TICKET_PROVIDER: ${TICKET_PROVIDER:-none}`, `TICKET_WEBHOOK_URL: ${TICKET_WEBHOOK_URL:-}`, `TICKET_WEBHOOK_TOKEN: ${TICKET_WEBHOOK_TOKEN:-}`, `TICKET_TIMEOUT_SECONDS: ${TICKET_TIMEOUT_SECONDS:-5}` next to the existing `ALERT_*` lines for **api** (`:99-105`) and **migrate** (`:72-74`). The migrate job imports the same settings module and runs `APP_ENV=production` (`:67`, `config.py:256-271`), so a missing `TICKET_WEBHOOK_URL` there would fail the migration job, not just the API.
- `scripts/check_prod_config.py` — add the `TICKET_WEBHOOK_URL` "stays optional" assertion next to the `ALERT_WEBHOOK_URL` one (`:157-165`), and require `TICKET_PROVIDER` to be a `${VAR:-}` passthrough (not a literal) like `LLM_PROVIDER` (`:193-200`).
- `.env.example` — add the four variables next to the alerting block (`:47-55`).
- `infra/docker-compose.yml` (local) — **do not** add `TICKET_*` under `environment:`; the api/scheduler services read the root `.env` through `env_file: ../.env` and repeating them under `environment:` would override them with empty strings. This exact trap is documented in the compose file itself (`:30-40`).

### 3. Orchestration service `apps/api/app/services/tickets.py` (new)

The provider layer must not touch the DB (same rule the LLM provider follows:
`providers/llm/base.py:1-10`). Orchestration therefore lives in a service, next
to `apps/api/app/services/alerting.py`.

| Symbol | Behaviour |
|---|---|
| `build_ticket_request(session, incident, service, event) -> TicketRequest` | Read-only assembly of the payload (see §"DATA / TRANSACTION FLOW"). |
| `idempotency_key(fingerprint, deployment_event_id) -> str` | `hashlib.sha256(f"{fingerprint}:{deployment_event_id or 'none'}".encode("utf-8")).hexdigest()`. Same helper as `services/detection.py:93-99` (`incident_fingerprint` uses `hashlib.sha256(...).hexdigest()`), so the two hashes read the same way. |
| `notify_incident_ticket(settings, *, incident_id, event, investigation_id=None) -> None` | **Never raises.** Opens its own session, builds the request, calls the provider, persists `ticket_id`/`ticket_url`, commits. Any exception → `logger.warning(...)` and return. |
| `resolve_incident_ticket(settings, *, incident_id) -> None` | Same, with `event="resolve"` and the **same** idempotency key as the create call. |

`event` vocabulary (requirement 7) — one enum of three strings, carried in the
request and in the webhook body:

- `"create"` — a ticket is opened for a newly created incident.
- `"update"` — the same ticket is refreshed with new information (e.g. the AI hypothesis after the investigation completes).
- `"resolve"` — the incident is resolved; the ticket is closed/annotated.

The webhook body uses `"event": "ticket.create" | "ticket.update" | "ticket.resolve"`,
mirroring the existing alerting webhook vocabulary `incident.created` /
`incident.resolved` / `investigation.done` (`services/alerting.py:137`, `:171`, `:203`).

### 4. Call sites (requirement 4 + 10)

| # | Call site | Exact location | Event | Notes |
|---|---|---|---|---|
| C1 | detection, after commit | `apps/api/app/services/detection.py:755-762` (commit) then the pending-alert loop `:764-782` | `create` for entries with `event == "created"`; `resolve` for entries with `event == "resolved"` (auto-resolve) | The loop already branches on `event` at `:768-778`. Detection is already committed at `:756`, so the ticket write is a **separate transaction** and cannot roll detection back. |
| C2 | manual resolve | `apps/api/app/services/incidents.py:141` (commit) then `:142-157` | `resolve` | Incident is committed at `:141` before the alert block. The existing `except Exception: logger.warning("Resolve alert hook failed")` at `:156-157` is the precedent for "never breaks the request". |
| C3 | investigation completed | `apps/api/app/services/investigation.py:637-646` — `_persist_success(...)` then `session.commit()` at `:638`, then `_notify_investigation_done(...)` at `:639-646` | `update` | This is the only place where a completed hypothesis exists. `_persist_success` writes `Investigation` + `InvestigationHypothesis` rows and they are committed together at `:638`, so an independent session can read them. |

**No signature changes** to `run_detection`, `resolve_incident`,
`execute_investigation`, or any `notify_*` in `services/alerting.py` — see
"RISKS / ASSUMPTIONS" for why `alerting.py` must stay untouched.

### 5. Where `ticket_id` / `ticket_url` are persisted

- Columns already exist: `apps/api/app/models/incident.py:78-81`
  (`ticket_id String(100)`, `ticket_url String(500)`, both nullable), added by
  migration `apps/api/migrations/versions/0005_incident_ticket_ref.py:22-39`
  (commit `3c02553`), with the partial index `ix_incidents_ticket_id`.
- Schema exposure already exists: `apps/api/app/schemas/incidents.py:34-36`,
  populated in `apps/api/app/services/incidents.py:43-44`.
- The write itself: `incident.ticket_id = result.ticket_id; incident.ticket_url = result.ticket_url; session.commit()`
  inside the ticket service's **own** session, created with
  `app.core.database.get_session_factory()()` (same pattern as the background
  investigation worker, `services/investigation.py:609`).

Why a separate session and not the caller's session:

- `run_detection` receives the request session (`services/detection.py:640-641`)
  and the endpoint keeps using it afterwards to queue investigations
  (`api/v1/endpoints/detection.py:38-52`). Committing ticket fields on that
  session would commit unrelated in-flight work (e.g. a half-built
  `Investigation`) or force a rollback that discards it.
- `resolve_incident` commits at `services/incidents.py:141` and then re-reads
  the incident at `:142` to build the response. A second commit on that session
  would change what the response contains.
- A dedicated session makes the ticket write transactionally isolated: the
  detection/resolve transaction is already durable (commit precedes the hook),
  and a ticket failure rolls back only the ticket row update. The incident row
  survives with `ticket_id IS NULL`, which the API already models as optional.

### 6. Webhook JSON / auth / timeout (requirement 3)

Mirror `providers/llm/openai_compatible.py:43-102` — that adapter already solves
exactly this problem (JSON out, bearer auth, explicit timeout, no secret in
errors).

- **Transport**: `httpx.post(url, json=payload, headers=headers, timeout=self._timeout)`
  (`openai_compatible.py:70-75`). `httpx` is already a dependency (`pyproject.toml:19`).
- **Timeout**: `settings.ticket_timeout_seconds`, default `5.0`, `gt=0`
  (`config.py:215` pattern for `alert_timeout_seconds`).
- **Auth**: `Authorization: Bearer {token}` when `ticket_webhook_token` is set
  (`openai_compatible.py:64-67`); header omitted entirely when unset.
- **Idempotency**: `Idempotency-Key: {idempotency_key}` header **and**
  `"idempotency_key"` in the body, so a downstream collector can dedupe
  create/update/resolve for the same incident.
- **Body** (JSON): `{"event": "ticket.create|ticket.update|ticket.resolve",
  "idempotency_key": …, "incident": {id, fingerprint, title, severity, status,
  rule_id, service, environment, started_at, occurrence_count, evidence_count},
  "deployment": {version, deployed_at, deployment_event_id} | null,
  "hypothesis": {cause, confidence} | null, "evidence": [{id, type,
  relevance_reason, timestamp}]}` — every key derived from fields that exist
  today (§DATA FLOW), nothing invented.
- **Response parsing**: read `ticket_id` / `ticket_url` from the response body.
  Minimal contract to state in the docstring: HTTP 2xx **and** a JSON object
  containing a non-empty `"ticket_id"` (string). `"ticket_url"` optional
  (may be absent for trackers that have no web UI).
- **Safe error mapping** (no secrets, no response bodies echoed):
  - `httpx.TimeoutException` → `TicketTimeoutError("Ticket request timed out")` (`openai_compatible.py:76-77`).
  - `httpx.HTTPError` → `TicketUnavailableError("Ticket request failed")`, `from None` — no URL/headers in the message (`openai_compatible.py:78-80`).
  - `response.status_code >= 400` → `TicketResponseError(f"Ticket provider returned HTTP {response.status_code}")` — status code only, never the body (bodies may echo the payload) (`openai_compatible.py:82-86`).
  - Non-JSON body / missing `ticket_id` → `TicketResponseError("Ticket response did not contain a ticket id")` (`openai_compatible.py:88-96`).
- **Logging**: never log `ticket_webhook_token`, never log the full URL if it
  carries a token query parameter, never log the response body. Log only
  provider name + error code, as `services/investigation.py:647-655` does
  (`logger.warning("Investigation provider failed investigation_id=%s code=%s", …)`).

### 7. `none` provider performs no network (requirement 8)

- `get_ticket_provider(settings)` returns `NoneTicketProvider()` for
  `"none"` — the factory itself does no I/O (`providers/llm/__init__.py:48`).
- `NoneTicketProvider.submit()` returns a result with `ticket_id=None` and
  performs no I/O at all.
- The service then **skips the DB write** when `result.ticket_id is None`, so
  nothing is written and no row is touched when tickets are disabled.
- Test 1 in the TEST MAP pins this by monkeypatching `httpx.post` to raise.

### 8. Failure isolation from Telegram / generic webhook (requirement 8)

- `services/alerting.py` is **not modified**. It owns Telegram + generic
  webhook only (`services/alerting.py:41-70`), is documented as "Never raises"
  (`:1-5`), and its `send_*` helpers swallow everything (`:53-57`, `:65-69`).
- The ticket path is a *separate* call with its *own* `try/except`, so a
  ticket failure cannot prevent Telegram/webhook delivery, and vice versa.
- The existing alerting call sites keep their current `except Exception:
  logger.warning(...)` wrappers (`detection.py:781-782`,
  `incidents.py:156-157`, `investigation.py:601-602`), so a ticket failure is
  logged the same way and never propagates.

### 9. Contract drift already present (must be fixed in the same change)

`apps/api/app/schemas/incidents.py:34-36` already exposes `ticket_id` /
`ticket_url`, but the committed OpenAPI document contains **zero** occurrences
of `ticket` (`packages/contracts/openapi/openapi.json` → `grep -c ticket` = 0)
and `apps/web/src/types/api.ts` likewise (0). The API already returns those
fields; the contract files were not regenerated after commit `3c02553`.
Implementation must run
`python -m scripts.export_openapi` (`scripts/export_openapi.py:26-40`) and
`npm run generate:types` (`apps/web/package.json:11`) so the contract and the
web types match the schema.

---

## DATA / TRANSACTION FLOW

### 9.1 Building `TicketRequest` from real shapes

Everything below comes from rows that already exist; nothing is invented.

| Request field | Source | Evidence |
|---|---|---|
| `incident_id`, `fingerprint`, `title`, `severity`, `status`, `rule_id`, `started_at`, `occurrence_count` | `Incident` model | `models/incident.py:27-103` (`fingerprint` at `:97`) |
| `service.name`, `service.environment` | `Service` via join | `repositories/detection.py:150-165` `get_incident()` returns `(Incident, Service, evidence_count)` in one query — reuse it |
| `evidence_count` | correlated subquery | `repositories/detection.py:153-158` |
| `evidence[]` (top 5, relevance-ranked) | `IncidentEvidence` + source rows | `repositories/investigations.py:40-58` `list_evidence()` returns `(IncidentEvidence, TelemetryEvent, MetricPoint, DeploymentEvent)`; relevance ranking precedent `services/investigation.py:222-232` + `_relevance_score` `:141-161` |
| `deployment.version`, `deployment.deployed_at`, `deployment_event_id` | linked deployment evidence | `IncidentEvidence.deployment_event_id` (`models/incident.py:159-164`) joined to `DeploymentEvent` (`models/deployment.py:17-38`); the rows are written by `services/correlation.py:291-319` (`deployments_before` → `add_deployment_evidence`) |
| `hypothesis.cause`, `hypothesis.confidence` (optional) | latest **completed** investigation + its rank-1 hypothesis | `repositories/investigations.py:109-117` `list_investigations()` (ordered `created_at desc`) filtered on `InvestigationStatus.COMPLETED` (`schemas/enums.py:25-29`), then `repositories/investigations.py:120-127` `list_hypotheses()` (ordered by `rank`); model `models/investigation.py:66-91` |
| `event` | caller | `create` / `update` / `resolve` |
| `idempotency_key` | computed | `sha256(f"{fingerprint}:{deployment_event_id or 'none'}")` |

**Latest deployment — how it is retrieved "without waiting".**
Two candidate sources exist in the code; pick one and pin it:

- `repositories/detection.py:111-131` `deployments_before()` — a *time-window*
  query relative to `incident.started_at`. Not stable: it changes if a
  deployment event is ingested later with `deployed_at <= started_at`.
- The incident's own **linked** deployment evidence (`incident_evidence.deployment_event_id`),
  written once per incident by `services/correlation.py:291-319` with
  `ON CONFLICT DO NOTHING` (`repositories/detection.py:246-281`).

Recommendation: take the deployment from the incident's linked evidence —
**the row with the greatest `DeploymentEvent.deployed_at`** among the incident's
deployment evidence. It needs no extra query (`list_evidence()` already returns
the joined `DeploymentEvent`), and it is the deployment the incident was
actually correlated with. Note that `correlate_evidence()` links deployments
for *every* rule (`services/detection.py:620-628` calls it unconditionally), so
a `smoke_check_failed` incident also gets deployment rows when a deployment
happened inside `detection_deployment_window_seconds` (`config.py:217`,
`correlation.py:291-292`).

**Optional completed AI hypothesis — how it is retrieved "without waiting".**
Pure DB reads, no polling, no sleep, no blocking on the background worker:
`list_investigations()` → newest row with `status == COMPLETED` → `list_hypotheses()`
→ `rank == 1`. If the investigation has not completed yet (the common case at
incident-creation time, because the investigation is queued as a background task
at `api/v1/endpoints/detection.py:43-52`), the field is simply absent — that is
why it is optional, and why the `update` event exists: the hypothesis arrives
with the later `update` call.

### 9.2 Sequence

```
POST /api/v1/detection/run
  └─ services/detection.py:640 run_detection(session)
       ├─ _persist_incident()  → Incident + evidence rows written (uncommitted)
  │                          (correlate_evidence at detection.py:620-627)
       ├─ session.commit()     → detection.py:755-756   ← DB state durable here
       └─ for alert in pending_alerts:  → detection.py:764-782
            ├─ alerting_service.notify_incident_created(...)   (unchanged)
            └─ tickets.notify_incident_ticket(event="create")  ← NEW, own session
                 ├─ session2 = get_session_factory()()
                 ├─ incident, service, count = repositories.detection.get_incident(session2, id)
                 ├─ request = build_ticket_request(...)   # evidence, deployment, optional hypothesis
                 ├─ key = sha256(f"{fingerprint}:{deployment_event_id or 'none'}")
                 ├─ provider = get_ticket_provider(settings)
                 ├─ result = provider.submit(request)      # network only for "webhook"
                 └─ if result.ticket_id:
                      incident.ticket_id = result.ticket_id
                      incident.ticket_url = result.ticket_url
                      session2.commit()          ← isolated transaction; rollback here
                                                    affects nothing above
```

Resolve paths:

```
PATCH /api/v1/incidents/{id}/resolve
  └─ services/incidents.py:116 resolve_incident(session)
       ├─ session.commit()                        → incidents.py:141
       ├─ detail = get_incident(session, id)      → incidents.py:142
       ├─ alerting_service.notify_incident_resolved(...)  (unchanged)
       └─ tickets.resolve_incident_ticket(event="resolve", same key)  ← NEW

auto-resolve (detection)
  └─ services/detection.py:515-560 _maybe_auto_resolve()
       └─ pending_alerts entry {"event": "resolved", …}  → detection.py:549-558
            └─ consumed by the same loop at detection.py:764-782 → event="resolve"
```

Investigation completion (the `update` event, and the only source of a hypothesis):

```
BackgroundTasks → services/investigation.py:605 execute_investigation(id)
  ├─ session = get_session_factory()()            → investigation.py:609
  ├─ provider.investigate(request)                → investigation.py:632
  ├─ _persist_success(...)                        → investigation.py:637
  ├─ session.commit()                             → investigation.py:638  ← hypotheses durable
  └─ _notify_investigation_done(...)              → investigation.py:639-646
       └─ tickets.notify_incident_ticket(event="update")  ← NEW (same key)
```

### 9.3 Idempotency key stability

`idempotency_key = sha256(f"{fingerprint}:{deployment_event_id or 'none'}")`

- `fingerprint` is immutable on the incident row (`models/incident.py:97`,
  computed at `services/detection.py:93-99`) and equals
  `sha256(f"{service_id}:{environment}:{rule_id}")`.
- `deployment_event_id` must be the id of the deployment linked to *this*
  incident (§9.1), so it is identical at create, update and resolve.
- The key is derived, never persisted, so no new column and no new migration is
  needed — `0005_incident_ticket_ref` already covers persistence of the result.
- The `event` string is deliberately **not** part of the key: the same key
  across create/update/resolve is what lets a downstream tracker treat the three
  calls as one ticket.

---

## TEST MAP

New tracked test file: `apps/api/tests/test_ticket_provider.py`.
(Guard: `git ls-files apps/api/tests/test_ticket_provider.py` must be empty before
writing — the TDD skill's "new tests belong in tracked files" rule.)

Runner (repo convention, `Makefile` `test-api`): `docker compose -f infra/docker-compose.yml run --rm api pytest -q`.
The api image does not mount source (`scripts/check_prod_config.py:283-291`
bans `COPY tests/` into the runtime stage), so **rebuild the image before
running the suite**.

| # | Test name (RED first) | Asserts | Fixtures / doubles |
|---|---|---|---|
| T1 | `test_none_provider_performs_no_network_call` | `get_ticket_provider(Settings(_env_file=None, ticket_provider="none"))` is a `NoneTicketProvider`; `submit(request)` returns `ticket_id is None`; `httpx.post` was **never** called (monkeypatched to raise `AssertionError`) | pure unit, no DB |
| T2 | `test_webhook_provider_posts_expected_json_and_returns_ticket` | The body carries `event`, `idempotency_key`, `incident.*`, `deployment`, `evidence`; the `Authorization: Bearer` header is present when the token is set; the result carries the parsed `ticket_id`/`ticket_url` | `httpx.MockTransport` (same technique as `app/smoke/probe.py:143-200`) or monkeypatched `httpx.post` |
| T3 | `test_webhook_provider_maps_timeout_and_http_error_without_leaking_secret` | timeout → `TicketTimeoutError`; HTTP 500 → `TicketResponseError` mentioning only `500`; **no** occurrence of the token or the raw response body in `str(exc)` | unit |
| T4 | `test_incident_ticket_is_persisted_after_detection` | Run detection with a `webhook` provider; the incident row ends up with `ticket_id`/`ticket_url` set to the provider's values; detection still reports `incidents_created == 1` | `db` fixture + `db` session from `tests/conftest.py:128-135`; provider injected by monkeypatching the ticket service's factory lookup |
| T5 | `test_ticket_failure_does_not_break_detection_or_alerting` | The provider raises `TicketTimeoutError`; `run_detection` still returns normally, the incident still exists with `ticket_id IS NULL`, and the Telegram/generic-webhook call still happened (spy on `alerting.send_webhook`) | `db` + spy |
| T6 | `test_idempotency_key_is_stable_across_calls` | Two calls for the same incident produce the same key; the key equals `sha256(f"{fingerprint}:{deployment_event_id or 'none'}")` exactly | pure unit |
| T7 | `test_resolve_uses_the_same_idempotency_key_as_create` | The key sent on `create` equals the key sent on `resolve` for the same incident | `db` + spy capturing the request |
| T8 | `test_none_provider_leaves_incident_ticket_columns_null` | With `ticket_provider="none"`, after detection the columns are `NULL` (no write happens) | `db` |
| T9 | `test_production_requires_ticket_webhook_url_when_provider_is_webhook` | `Settings(app_env="production", …, ticket_provider="webhook", ticket_webhook_url="")` raises `ProductionConfigError` whose message contains `"TICKET_WEBHOOK_URL"` and **not** any secret value | add to `apps/api/tests/test_production_config.py` |
| T10 | `test_production_rejects_an_unsupported_ticket_provider` | `ticket_provider="jira"` → `ProductionConfigError` naming `"TICKET_PROVIDER"` | same file |
| T11 | `test_production_accepts_ticket_provider_none` | `ticket_provider="none"` is legal in production (no error) | same file |

Regression tests that must stay green (requirement 9, "existing Telegram/webhook
behavior unchanged"):

- `apps/api/tests/test_new_rules.py:163-180` — `test_alerting_never_raises_without_config` (asserts `send_telegram`/`send_webhook` return `False` when unconfigured).
- `apps/api/tests/test_operator_auth.py:214-258` — `test_resolve_alert_failure_is_logged` (asserts a raising alert hook is swallowed and logged).
- `apps/api/tests/test_lifecycle.py` — acknowledge/resolve/auto-resolve transitions.
- `apps/api/tests/test_migration.py:30-134` — `alembic_version == "0005_incident_ticket_ref"`, the ticket columns, and `ix_incidents_ticket_id` already assert the persistence target exists.

Pinned counts that will move (not caused by this change, but must be updated in
the same commit if LANGKAH 4 lands first): `apps/api/tests/test_incidents_api.py:211`
and `:231` assert `evaluated_rules == 4`; adding the `smoke_check_failed` rule
makes it 5.

TDD hygiene notes for the implementer:

- `get_settings()` is `lru_cache`d (`config.py:273-274`) and `Settings` is a
  module-level singleton — the exact leak the TDD skill warns about. Use
  `monkeypatch.setattr(settings, "ticket_provider", …)` on the cached instance
  (the pattern already used at `tests/test_new_rules.py:171-173`), never
  `Settings()` construction alone, and never rely on import-time env.
- `Settings` reads `.env` (`config.py:143-149`), so a developer's real `.env`
  can leak into a test. The suite already neutralizes this for auth via the
  autouse fixture `tests/conftest.py:93-113`; add the same `monkeypatch` guard
  for the ticket fields in the ticket tests.
- Every assertion above must be able to fail: assert on the exact header /
  body key / code string, not on "contains 'ticket'".
- After the RED run, confirm each new test actually FAILs for the right reason
  (missing provider), not on an import error.

Focused commands:

```
docker compose -f infra/docker-compose.yml build api
docker compose -f infra/docker-compose.yml run --rm api pytest tests/test_ticket_provider.py -q
docker compose -f infra/docker-compose.yml run --rm api pytest -q          # full backend suite
python -m scripts.export_openapi            # regenerate packages/contracts/openapi/openapi.json
cd apps/web && npm run generate:types && npm test -- --run && npm run build
```

---

## RISKS / ASSUMPTIONS

**Assumptions (must be confirmed by the user — the LANGKAH 5 text is not in the repo;**
**the only trace of it in the working tree is the dispatch file `.loop/tasks/SMOKE-5-AUDIT.dispatch.md`)**

1. **Provider vocabulary.** The dispatch names "`none`/webhook provider"; the map uses exactly `none` and `webhook`. No `jira`/`github` provider is planned.
2. **Webhook response contract.** Assumed: HTTP 2xx + JSON body with a non-empty `ticket_id` string; `ticket_url` optional. If the intended tracker returns a different shape, the parsing point is one function (`WebhookTicketProvider.submit`) and the contract is one docstring line.
3. **Event vocabulary.** Assumed `create`/`update`/`resolve` with body values `ticket.create`/`ticket.update`/`ticket.resolve`. If the user expects `opened`/`commented`/`closed`, only the enum and the three call sites change.
4. **"Update" trigger.** Assumed: the investigation completing (`services/investigation.py:637-646`) — the only moment a hypothesis exists. Alternative: detection's `action == "updated"` path (`services/detection.py:740-741`) — but that path currently produces no alert and no hypothesis, so it would carry less information.
5. **`none` is legal in production.** If the user wants tickets mandatory in production, that is a config change plus a new compose requirement, and it would break every deployment that has not set the variables — flag before implementing.

**Risks**

1. **Idempotency-key drift (medium).** The key is derived, not stored. If a `deployment_events` row with `deployed_at <= incident.started_at` is ingested *after* the ticket was created, the incident's linked deployment evidence can change (the correlation window is `detection_deployment_window_seconds`, `config.py:217`) and the key would change between create and resolve. Mitigation options: (a) accept and document it — the `deployment_event_id` in the key is taken from the *linked evidence*, which only grows via `ON CONFLICT DO NOTHING` inserts (`repositories/detection.py:246-281`) and only for deployments inside the window; (b) hard guarantee → add a nullable `ticket_idempotency_key` column in a **new** migration `0006` and persist it on first create. Option (b) is one column and one read/write, but it is a migration and therefore outside this map's stated scope (0005 already landed).
2. **Contract drift is pre-existing (medium).** `packages/contracts/openapi/openapi.json` and `apps/web/src/types/api.ts` contain zero `ticket` occurrences while the API already returns the fields. If the ticket implementation ships without regenerating them, the web client and the published contract stay wrong. Regenerating is a separate, mechanical step (§9 above).
3. **Concurrency on the ticket write (low).** Two detection runs could both try to create a ticket for the same incident. The key is identical, so a well-behaved downstream tracker dedupes; but the *row update* is last-writer-wins on `incidents.ticket_id`. The `ix_incidents_ticket_id` index is non-unique (`0005_incident_ticket_ref.py:33-39`), so the database does not enforce one-ticket-per-incident. Acceptable for now; a unique constraint on `(id, ticket_id)` is not meaningful — the enforcement belongs in the provider.
4. **Blocking network call inside a request (low-medium).** The webhook POST happens synchronously in the request path (C1/C2), mirroring the existing alerting behaviour (`services/alerting.py:53-57`). Worst case adds `ticket_timeout_seconds` (5 s) to a detection/resolve request. The alerting code sets the precedent; a background-task variant is possible but would change the alerting semantics and is not requested.
5. **Migration service shares production Settings (low).** `infra/docker-compose.prod.yml:61-74` runs the migrate job with `APP_ENV=production`, so the new production checks fire there too. If `TICKET_PROVIDER=webhook` is set globally but `TICKET_WEBHOOK_URL` is not passed to the migrate service, **the migration job fails**. Both services must receive the four variables.
6. **Local compose override trap (low).** Adding `TICKET_*` under `environment:` in `infra/docker-compose.yml` would override the root `.env` values with empty strings — exactly the trap documented in that file at `:30-40`. Use `env_file` only.
7. **Secret leakage (low, but security-relevant).** `ticket_webhook_token` must never appear in a log line, an exception message, or a stored `Incident` column. The `Incident` table has no secret column and none may be added; the provider returns only `ticket_id`/`ticket_url`. If the webhook URL itself embeds a token as a query parameter, do not log the URL — the error mapping in §6 deliberately logs no URL at all.
8. **Backward compatibility of the alerting module (must-hold).** `apps/api/app/services/alerting.py` keeps its current public surface (`send_telegram`, `send_webhook`, `notify_incident_created`, `notify_incident_resolved`, `notify_investigation_done`). Adding ticket parameters to those functions would break the existing monkeypatches at `apps/api/tests/test_operator_auth.py:219-223` and `apps/api/tests/test_new_rules.py:163-180` and would widen the blast radius of a ticket bug across three notification channels. The ticket path therefore stays a separate service with separate `try/except`.
9. **Environment drift between the caller and the ticket service (low).** `services/detection.py:645` and `services/incidents.py:148` read settings through `get_settings()` (cached), while `services/investigation.py:608` does the same. The ticket service must take `Settings` as a parameter (as `services/alerting.py` does: `send_telegram(settings, …)` at `:41-46`) rather than re-reading the cache, so tests can inject a modified instance.

---

## EVIDENCE

Commands run (all read-only): `git show --stat 3c02553`, `git show --name-only 3c02553`,
`git status` (read), `grep -rn` over `apps/api`, `apps/web/src`, `packages/contracts`,
`scripts`, `eval`, `.loop/tasks`; `cat -n` over every file cited above;
`python3 -c` JSON introspection of `packages/contracts/openapi/openapi.json`;
`grep -c ticket` over the OpenAPI document and `apps/web/src/types/api.ts`;
Hermes Brain MCP `hermes_skill_get` × 3.

Key anchors, verbatim:

- `apps/api/app/models/incident.py:78-81` — `ticket_id` / `ticket_url` columns, comment already says "produced by the ticket provider (see app.providers.tickets)".
- `apps/api/migrations/versions/0005_incident_ticket_ref.py:22-39` — the columns + `ix_incidents_ticket_id`; commit `3c02553` touched exactly 5 files (model, schema, service, migration, migration test).
- `apps/api/app/providers/llm/base.py:64-134` — frozen request/result dataclasses, Protocol, error hierarchy (the template for `providers/tickets/base.py`).
- `apps/api/app/providers/llm/__init__.py:47-64` — the factory template.
- `apps/api/app/providers/llm/openai_compatible.py:64-102` — bearer header, explicit timeout, safe error mapping without secret or body leakage.
- `apps/api/app/services/alerting.py:19-70` — `_post_json` + `send_telegram` + `send_webhook`, never raising; `:113-215` — the three `notify_*` helpers and their payload vocabulary.
- `apps/api/app/services/detection.py:755-782` — commit, then the pending-alert loop that is the exact insertion point for C1.
- `apps/api/app/services/incidents.py:141-157` — resolve commit then the alert hook (insertion point for C2).
- `apps/api/app/services/investigation.py:637-646` — persist + commit of the hypothesis, then the notification (insertion point for C3).
- `apps/api/app/core/config.py:90-139`, `:211-215`, `:223-238`, `:256-271` — the production-problem function and the field blocks to extend.
- `apps/api/app/repositories/detection.py:111-131`, `:150-165`, `:255-281` — `deployments_before`, `get_incident` (incident+service+count in one query), insert-only evidence.
- `apps/api/app/repositories/investigations.py:40-58`, `:109-127` — `list_evidence`, `list_investigations`, `list_hypotheses`.
- `apps/api/app/services/correlation.py:291-319` — where deployment evidence is linked to the incident.
- `apps/api/app/services/detection.py:93-99` — `incident_fingerprint`, the existing `sha256(...).hexdigest()` idiom reused by `idempotency_key`.
- `apps/api/app/core/database.py:37-46` — `get_session_factory()` (used for the isolated ticket session).
- `apps/api/tests/test_production_config.py:19-52` — `PRODUCTION_ENV_NAMES` + `build_settings()`; the new ticket env names must be added to that tuple or the ambient env can leak in.
- `apps/api/tests/test_new_rules.py:163-180`, `apps/api/tests/test_operator_auth.py:214-258`, `apps/api/tests/test_lifecycle.py`, `apps/api/tests/test_migration.py:30-134` — the regression suite that must stay green.
- `apps/api/tests/test_incidents_api.py:211`, `:231` — pinned `evaluated_rules == 4`.
- `infra/docker-compose.prod.yml:61-105` — migrate + api production environments; `infra/docker-compose.yml:30-40` — the env_file override trap; `scripts/check_prod_config.py:143-200` — the required/optional env assertions; `.env.example:47-55` — the alerting block to extend.
- `packages/contracts/openapi/openapi.json` and `apps/web/src/types/api.ts` — 0 occurrences of `ticket`, i.e. the contract is already behind the schema.

Not done (deliberately, read-only scope): no source/test/config file created or
modified, no git write command, no DB access, no network call, no secret read,
`.loop/state.md` untouched, `apps/api/app/providers/tickets/` and
`apps/api/app/services/tickets.py` are **proposals only** — they do not exist
in the working tree yet.
