STATUS: done

# SMOKE-6B — strict local collector + clean Compose build

Fixes review HIGH **#4** (collector not fail-closed for JSON/oversize/path,
`/events` crashes on corrupt JSONL) and MEDIUM **#5** (collector build depends
on a pre-existing local image tag). Review issues #1, #2, #3, #6, #7, #8 are
**not** in this slice and were not touched.

## SKILLS LOADED

| Skill | Source | Status |
|---|---|---|
| `test-driven-development` | Hermes Brain MCP `hermes_skill_get(name="test-driven-development")` | loaded in full (v1.1.0) earlier in this session. Applied: one failing test per behaviour, RED verified before the implementation, fix the code and never the assertion, real local server over mocks, `try/finally` for every resource the test creates. |
| `security-audit` | Hermes Brain MCP, loaded earlier in this session | applied: no unbounded body read, no payload/header/query logging, no secret in logs, fail-closed on malformed input. |

## FILES CHANGED

| File | Change |
|---|---|
| `scripts/alert_collector.py` | Rewritten to be a strict, fail-closed sink: only `POST /tickets` accepts a body; bounded numeric `Content-Length` (1..65536); JSON-object body only; `incident_id`/`event`/`idempotency_key` required and non-empty; `event` allowlist `create`/`update`/`resolve`; invalid requests never reach the log; `GET /events` reads the log's tail, skips corrupt lines with an explicit `X-Skipped-Events` count, and returns at most the last 100 events; append is lock-guarded and creates the parent directory; only the request line is logged. |
| `apps/api/tests/test_alert_collector.py` | Rewritten: a `try/finally` collector fixture plus 26 tests over a real local socket (health, happy path, wrong path, malformed/negative/zero/missing/invalid `Content-Length`, oversize, malformed JSON, non-object body, missing/invalid fields, unknown event, invalid body never persisted, missing file, corrupt JSONL, 100-event bound). |
| `infra/docker-compose.yml` | The `alert-collector` service now carries its **own** `build` definition (same context and Dockerfile as the api) and its own image tag, so `docker compose build alert-collector` works from a clean checkout. |
| `.loop/tasks/SMOKE-6B-FIX.result.md` | This artifact. |

Not edited: `scripts/run_scenario.py`, `scenarios/`, `Makefile`, `README.md`,
`.env`, app source, other tests, unrelated files. No git action, no deploy, no
external HTTP, no shared/prod DB, no Hermes-Office.

## RED EVIDENCE

```
$ docker compose -f infra/docker-compose.yml build api
$ docker compose -f infra/docker-compose.yml run --rm --no-deps api \
    pytest tests/test_alert_collector.py -q
FAILED tests/test_alert_collector.py::test_only_the_tickets_path_accepts_posts
FAILED tests/test_alert_collector.py::test_an_invalid_content_length_is_rejected[...Content-Length: abc...]
FAILED tests/test_alert_collector.py::test_an_invalid_content_length_is_rejected[...Content-Length: -5...]
FAILED tests/test_alert_collector.py::test_an_invalid_content_length_is_rejected[...Content-Length: 0...]
FAILED tests/test_alert_collector.py::test_an_invalid_content_length_is_rejected[...no Content-Length...]
FAILED tests/test_alert_collector.py::test_an_oversize_body_is_rejected_without_reading_it
FAILED tests/test_alert_collector.py::test_malformed_json_is_rejected
FAILED tests/test_alert_collector.py::test_a_payload_with_missing_or_invalid_fields_is_rejected[payload0..7]
FAILED tests/test_alert_collector.py::test_an_invalid_body_is_never_persisted
FAILED tests/test_alert_collector.py::test_corrupt_lines_are_skipped_and_counted
FAILED tests/test_alert_collector.py::test_only_the_last_hundred_events_are_returned
18 failed, 8 passed, 1 warning in 17.90s
```

Every failure was the missing behaviour: the old collector answered `200` to
`POST /anything` and to malformed bodies, crashed on a non-numeric
`Content-Length`, wrote a `_raw` object to the log, had no event allowlist and
no field validation, read the whole log into memory, and let a corrupt JSONL
line raise `JSONDecodeError` out of the request.

## GREEN EVIDENCE

Focused collector tests:

```
$ docker compose -f infra/docker-compose.yml run --rm --no-deps api \
    pytest tests/test_alert_collector.py -q
26 passed, 1 warning in 15.81s
```

Affected suites (collector + the scenario that drives it + the mock provider):

```
$ docker compose -f infra/docker-compose.yml run --rm --no-deps api \
    pytest tests/test_alert_collector.py tests/test_scenario_bad_deploy.py \
           tests/test_scenario_db_pool_exhaustion.py tests/test_llm_mock.py -q
42 passed, 1 warning in 28.08s
```

Full backend suite:

```
$ docker compose -f infra/docker-compose.yml run --rm api pytest -q \
    --ignore=tests/test_make_scenario_targets.py
314 passed, 1 skipped, 1 warning in 104.07s (0:01:44)
```

`tests/test_make_scenario_targets.py` is **excluded and not mine**: it is a
new, untracked file from another worker's slice, and it fails at *collection*
with `IndexError: 3` on `Path(__file__).resolve().parents[3]` because the
image copies `apps/api/tests` to `/app/tests` (there is no fourth parent
there). That is a path assumption in a file outside my ownership, not a
regression from this change — it fails identically with and without my diff.

Eval contract tests:

```
$ docker compose -f infra/docker-compose.yml run --rm --no-deps api pytest eval/tests -q
16 passed in 0.16s
```

Production config gate (production stays collector-free):

```
$ grep -c "alert-collector" infra/docker-compose.prod.yml
0
$ python3 scripts/check_prod_config.py
OK: production compose + image checks passed
```

## COMPOSE EVIDENCE

**Build from the compose definition (review #5):**

```
$ docker compose -f infra/docker-compose.yml build alert-collector
#25 DONE 0.1s
 Image ai-incident-investigator-alert-collector Built
```

It builds on its own — no pre-existing `ai-incident-investigator-api` tag and no
dependency on the api service having been built first.

**Image facts:**

```
$ docker compose -f infra/docker-compose.yml run --rm --no-deps --entrypoint python \
    alert-collector -c "import os; print('uid', os.getuid()); \
      print('collector present:', os.path.exists('/app/scripts/alert_collector.py')); \
      print('state dir owner:', os.stat('/var/lib/investigator-smoke').st_uid)"
uid 10001
collector present: True
state dir owner: 10001
```

The runtime uid is still 10001 and `/var/lib/investigator-smoke` is
image-owned by that uid, so the named-volume mount is writable.

**Up + disposable live probe:**

```
$ docker compose -f infra/docker-compose.yml up -d --build alert-collector
 Container ai-incident-investigator-alert-collector Recreated
 Container ai-incident-investigator-alert-collector Started
$ docker compose -f infra/docker-compose.yml ps alert-collector
ai-incident-investigator-alert-collector  ai-incident-investigator-alert-collector  Up 8 seconds (healthy)
```

The healthcheck uses the runtime `python` binary and reports `healthy`.

Live HTTP against the running container:

```
health:        (200, {'ok': True})
post ok:       (200, {'ticket_id': 'LOCAL-probe-1', 'ticket_url': '/tickets/LOCAL-probe-1'})
post bad path: (404, {'error': 'not_found'})
post bad json: (400, {'error': 'invalid_json', 'detail': 'body must be a JSON object'})
post bad fields:(400, {'error': 'invalid_payload', 'detail': 'incident_id must be a non-empty string'})
events:        200, 100 events, newest first
```

**Cleanup:** the container `ai-incident-investigator-alert-collector` and the
volume `ai-incident-investigator_alert_collector_data` created by this task
were removed afterwards; no collector container or volume remains.

## NOTES

- **Event representation.** `GET /events` keeps the shared contract body
  exactly `{"events":[valid payload objects...]}` — the corrupt-line count
  travels in the `X-Skipped-Events` header so the body shape does not change.
  A corrupt line is **skipped and counted**, not a 500: one bad line must not
  make the whole history unreadable. The tests pin that decision.
- **Bounded reading.** The event log is read from its tail (at most 256 KiB),
  never as an unbounded whole-file read, and at most the last 100 events are
  returned.
- **Body cap.** A body larger than 64 KiB is refused with `413` *without*
  reading it; a missing, non-numeric, zero or negative `Content-Length` is
  refused with `400`. Neither reads an unbounded body from the socket.
- **No `_raw`, no `LOCAL-unknown`.** A malformed body is never persisted, and
  the ticket id is always derived from a validated non-empty `incident_id`.
- **Concurrency.** `HTTPServer` is single-threaded, so requests are already
  serialised; the append additionally takes a lock so the log stays safe if the
  server is ever made threaded. The parent directory is created on demand.
- **Logging.** Only the request line is logged — never a body, a header, or a
  query string. `/tickets` carries no secret query.
- **Production stays collector-free.** `infra/docker-compose.prod.yml` is
  unchanged and still has no `alert-collector` service;
  `scripts/check_prod_config.py` passes.
- **Untouched review issues.** #1 (CLI `--verify` proves nothing), #2 (Makefile
  shell injection), #3 (scenario loader accepts pilot URLs), #6 (unbounded
  auto-resolve loop), #7 (E2E test leaks the collector on assertion failure),
  #8 (scenario path traversal) belong to other slices and were deliberately left
  alone.

---

# Addendum — SMOKE-6E: collector log sanitization

Review issue **3** of `.loop/tasks/SMOKE-6-REREVIEW.review.md` (MEDIUM): the
collector still logged the query string, so a local token in a query could land
in stdout / the container log.

## SKILLS LOADED

- `test-driven-development` — Hermes Brain MCP `hermes_skill_get(name="test-driven-development")`,
  loaded in full (v1.1.0) earlier in this session. Applied: one failing test
  per behaviour, RED verified before the implementation, fix the code and never
  the assertion, real local server over mocks.

## FILES CHANGED (addendum)

| File | Change |
|---|---|
| `scripts/alert_collector.py` | `log_message` no longer prints the default request line. It rebuilds the line from the request method and `urlsplit(self.path).path` (query string dropped) plus the status code. `from urllib.parse import urlsplit` added. |
| `apps/api/tests/test_alert_collector.py` | New test `test_a_query_string_is_never_logged`: three requests whose path carries `?token=<marker>`; the captured stdout/stderr must not contain the marker. |
| `.loop/tasks/SMOKE-6B-FIX.result.md` | This addendum. |

Nothing else was edited — no runner, Makefile, Compose, README, env, app
source, other test, or unrelated file. No git action, no external HTTP, no
deploy, no secret read, no shared/prod DB, no Hermes-Office.

## RED EVIDENCE

```
$ docker compose -f infra/docker-compose.yml build api
$ docker compose -f infra/docker-compose.yml run --rm --no-deps api \
    pytest tests/test_alert_collector.py -q
FAILED tests/test_alert_collector.py::test_a_query_string_is_never_logged - a...
1 failed, 26 passed, 1 warning in 16.38s
```

The failure was the missing behaviour: the marker from
`POST /tickets?token=<marker>` appeared in the captured collector output,
because `BaseHTTPRequestHandler`'s default log line contains the whole request
target. The 26 pre-existing collector tests were unaffected.

## GREEN EVIDENCE

Collector test file:

```
$ docker compose -f infra/docker-compose.yml run --rm --no-deps api \
    pytest tests/test_alert_collector.py -q
27 passed, 1 warning in 16.39s
```

(The first GREEN run reported one setup ERROR in
`test_a_payload_with_missing_or_invalid_fields_is_rejected[payload6]` — a
PostgreSQL connection error from the session-scoped `migrated_database`
fixture while the api container was being rebuilt, not a behaviour failure. The
immediate re-run was green with all 27 tests.)

Collector plus the scenario that drives it:

```
$ docker compose -f infra/docker-compose.yml run --rm --no-deps api \
    pytest tests/test_alert_collector.py tests/test_scenario_bad_deploy.py -q
59 passed, 1 warning in 20.81s
```

Live check of what the collector now writes (three requests, each with a
marker in the query):

```
alert_collector: POST /tickets 200 -
alert_collector: GET /events 200 -
alert_collector: GET /health 200 -
```

No query, no header, no body.

Scoped diff check:

```
$ git diff --check -- scripts/alert_collector.py apps/api/tests/test_alert_collector.py
exit 0
$ git diff --check          # whole tree
exit 0
```

## NOTES

- The strict collector contract is unchanged: only `POST /tickets` accepts a
  body, the bounded `Content-Length`, the object-JSON rule, the required
  fields and the event allowlist all behave exactly as before. The log line
  format is the only difference.
- The status code is still emitted, so an operator can see that a request was
  answered; the path is kept because it is safe (no query). Neither a header,
  a body, nor a payload is ever logged.
- `urlsplit(self.path).path` also normalises the path for `/health` and
  `/events`, so a query on those routes is stripped the same way.
