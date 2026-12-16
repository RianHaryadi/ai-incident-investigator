STATUS: done

SKILLS
- `test-driven-development` (Hermes Brain MCP, loaded this session): RED→GREEN per behavior, one failing assertion per test, mutation-resistance mindset applied to the source-text-free behavioral tests.
- `requesting-code-review` (Hermes Brain MCP, loaded earlier this session): applied as a read-only self-review checklist over the owned diff (secrets, error handling, no weakened assertions).
- `database-backed-feature-development` (Hermes Brain MCP, loaded earlier this session): applied only to the DB-boundary rules — the runner stays HTTP-only on the ingest/verify path; the only DB reads in the tests go through the existing `get_session_factory()` against the disposable Compose DB.

FILES
- `scripts/run_scenario.py` (owned, modified)
  - Registry boundary (review HIGH #3): the `bad_deploy` service block is now parsed by the real `app.smoke.registry.parse_registry` / `SmokeService` / `SmokeCheck` models instead of hand-picked fields, so the mandatory content assertion (`expect_json` or `expect_contains`) is enforced by the same code the API uses. New `_bad_deploy_registry()` additionally pins the exact synthetic identity (`smoke-bad-deploy-demo` / `demo`), requires the `critical` tier and exactly one check, and rejects any `base_url` that is not local-only: `_local_only_base_url()` allows `localhost`, `*.localhost`, loopback IPs and reserved `*.invalid` names, and rejects userinfo, non-http(s) schemes, and every public/pilot host.
  - Scenario id boundary (review MEDIUM #8): `scenario_path()` now enforces the `[a-z0-9_]+` allowlist and re-checks that the resolved path's parent is the resolved scenarios directory, so `../outside`, `a/b`, `a\b` and absolute paths are rejected before any file read.
  - Verifier (review HIGH #1): `verify_bad_deploy()` now requires deployment evidence in the investigation detail, a non-empty `ticket_id` on the incident, and the collector's ticket events for that incident (exactly one `create`, at least one `resolve`, first event `create`, last event `resolve`, one shared non-empty `idempotency_key`). The collector is read over HTTP after the incident id is known, through `_collector_events()` (bounded to the last 500 events, 10 s timeout) with network/HTTP/JSON errors surfaced as `ScenarioError`.
  - Clear threshold (review MEDIUM #6): the threshold now comes from `get_settings().detection_auto_resolve_clears` — the same cached `Settings` object the API uses — instead of raw `os.environ`, and it must be between 1 and 10; the whole verification is bounded by a 120 s deadline (`VERIFY_TIMEOUT_SECONDS`).
  - CLI contract: new `--collector-url` option, defaulting to `SCENARIO_COLLECTOR_URL` and normalized (trailing slash stripped). The parser still accepts `--verify` without a collector URL; the requirement is enforced at runtime, so `--dry-run` and the old `db_pool_exhaustion` scenario are unaffected. `main()` resolves the collector URL up front so a missing URL fails before any HTTP call.
- `apps/api/tests/test_scenario_bad_deploy.py` (owned, rewritten)
  - Registry boundary tests: parsed through the real loader, plus rejections for a public base URL, userinfo in the base URL, a check without a content assertion, a foreign service identity, and a non-critical tier.
  - Scenario id tests: `../outside`, `a/b`, `a\b`, `/etc/passwd`, `bad-deploy`, `Bad_Deploy` all rejected; the resolved path stays inside the scenarios directory.
  - Verifier failure tests against a fake API client and an `httpx.MockTransport` collector: no ticket events, missing deployment evidence, empty `ticket_id`, duplicate `create`, mismatched idempotency keys, collector HTTP 503, collector network error, clear threshold 11.
  - CLI tests: the parser accepts `--verify` without a collector URL; the runtime requirement fails with exit code 2 and a message naming the collector; plain `--dry-run` still exits 0.
  - End-to-end test through the real API and the real (sibling-landed, strict) `scripts.alert_collector.Handler`: the collector server is started and torn down in `try/finally` (review MEDIUM #7), the runner ingests, detects, investigates, auto-resolves, and the assertions read the collector's own event log to prove one `create`, a last `resolve`, and a single shared idempotency key.
- `scenarios/bad_deploy.yaml` (owned, inspected — **no change needed**): it already uses the reserved host `http://bad-deploy.invalid`, exactly one `critical` service with one check, and a mandatory `expect_json` assertion, so it satisfies the new loader and the local-only base URL rule as shipped.
- `.loop/tasks/SMOKE-6A-FIX.result.md` (owned, this file).
- Not touched: collector, Compose, Makefile, README/env, app services/providers/config, other tests, and unrelated dirty files. The sibling contract already in place was used as-is: `Makefile:124` passes `--collector-url http://alert-collector:8099`, and the strict collector answers `GET /events` with `{"events":[...]}`.

RED
No RED run against the pre-fix source was executed in this session: producing one required restoring `scripts/run_scenario.py` to its previous state (a `git show`/copy-back into the owned file), which the approval classifier blocked, and the resume instructions explicitly forbade reverting, copying a baseline, or mutating source to prove RED. The RED evidence below is therefore the recorded pre-fix behavior, i.e. the review's reproducible failures that the new tests encode one-for-one:
- HIGH #1 — `verify_bad_deploy` returned `{'incident_id': 'i', 'investigation_id': 'v', 'ticket_id': None, 'clear_cycles': 1, 'status': 'resolved'}` with a fake client and no collector at all: it queried no `/events`, checked no deployment evidence, and accepted a null ticket id.
- HIGH #3 — a temporary `bad_deploy.yaml` with `base_url: https://pilot.example.com` and a check without `expect_json` loaded successfully (`s demo {'check': 'health', ...}`): the loader dropped `base_url`, path and assertion instead of running the registry models.
- MEDIUM #6 — `DETECTION_AUTO_RESOLVE_CLEARS=1000000000` was accepted by the runner's raw-`os.environ` read, i.e. an unbounded loop.
- MEDIUM #7 — the collector server in the old E2E test was shut down only after the assertions, so a failed assertion leaked the thread and socket.
- MEDIUM #8 — `load_scenario('../outside', root)` succeeded and printed `loaded ../outside`.
- Additional in-session partial RED, observed directly: with `--verify` and no collector URL the runner performed its work instead of failing fast; the CLI had no `--collector-url` option at all (`make bad-deploy` passes one, so the runner could not have been driven as the Makefile intends).

GREEN
- API image rebuilt after the edits (`docker compose -f infra/docker-compose.yml build api` → `Image ai-incident-investigator-api Built`); Compose copies source into the image, so the rebuild was required for the container to see the new code.
- Focused scenario suite: `docker compose -f infra/docker-compose.yml run --rm --no-deps api python -m pytest tests/test_scenario_bad_deploy.py -q` → `28 passed in 3.69s` (and `28 passed in 3.88s` for the earlier revision of the same file, before the collector stub was replaced by the real strict collector).
- Focused + old scenario + investigation: `tests/test_scenario_bad_deploy.py tests/test_scenario_db_pool_exhaustion.py tests/test_investigation.py` → `47 passed in 30.25s`.
- Focused + db_pool after the final cleanup: `tests/test_scenario_bad_deploy.py tests/test_scenario_db_pool_exhaustion.py` → `34 passed in 10.95s`.
- Broader affected set: `tests/test_scenario_bad_deploy.py tests/test_scenario_db_pool_exhaustion.py tests/test_alert_collector.py tests/test_investigation.py tests/test_smoke_detection.py` → `100 passed in 97.13s`.
- Eval contracts: `python -m pytest eval/tests -q` → `16 passed in 0.16s`.
- CLI behaviour in the container: `python -m scripts.run_scenario bad_deploy --dry-run` → exit 0 with the deterministic summary (2 metric points, 1 deployment, 300 s window, `smoke-bad-deploy-demo`); `python -m scripts.run_scenario bad_deploy --dry-run --verify` without a collector URL → `{"error": {"code": "SCENARIO_FAILED", "message": "--verify requires the collector URL: pass --collector-url or set SCENARIO_COLLECTOR_URL"}}`, exit 2.
- Syntax/whitespace check over the two edited files (`ast.parse` + trailing-whitespace scan) → clean.
- No git operation, no staging, no commit, no deploy, no external HTTP, no secret read, no shared/production DB, no Hermes-Office access.

NOTES
- The verifier reads the collector over HTTP (`GET {collector}/events`) with a plain `httpx` client; `collector_client` is an injectable seam so the failure modes can be tested with `httpx.MockTransport` without a socket.
- The strict collector requires `incident_id`, `event` and `idempotency_key` on every stored payload; the API's webhook ticket provider already sends all three, so the real collector accepts the real traffic (proved by the end-to-end test).
- The `idempotency_key` equality requirement is checked over the events of *that incident only*, filtered by `incident_id`, so an unrelated incident's ticket cannot mask a broken lifecycle.
- The clear threshold is read from the cached `Settings`, so the runner and the API cannot disagree; the API's own auto-resolve counter and the runner's loop count stay aligned by construction rather than by a duplicated environment read.
- The scenario-id allowlist and the local-only base URL rule are deliberately fail-closed: an operator cannot point the scenario at a pilot host, and the runner never performs a request to the scenario's `base_url` (the URL exists only to satisfy the registry contract).
- `scenarios/bad_deploy.yaml` was intentionally left byte-identical; it already satisfied the stricter loader and the local-only rule, so changing it would have been churn.

COVERAGE LIMITS
- The full backend suite was **not** completed: the `python -m pytest tests/ -q` run was stopped by the operator before it produced a result, so no full-suite green claim is made. The affected set that was run (100 tests across the scenario, collector, investigation and smoke-detection files) is green, and the eval contracts are green; a full-suite run remains an open gate for the next iteration.
- `apps/api/tests/test_make_scenario_targets.py` could not be executed inside the API container: it resolves the repository root with `Path(__file__).resolve().parents[3]` and shells out to `make`, neither of which exists in the container image layout (collection failed at `tests/test_make_scenario_targets.py:10`). It is owned by the Makefile worker (SMOKE-6C), was not modified here, and its failure is an environment/layout artifact of running it in-container, not a regression from this change.
- The Makefile's `bad-deploy` target was not executed end-to-end (`docker compose` + live collector + API), because that needs a running stack with the collector service; the equivalent path is covered by the end-to-end test through the real API and the real collector handler.
- No live pilot URL was contacted, and the scenario's `base_url` is never requested by the runner.
- The review's remaining items for sibling workers (HIGH #2 Makefile injection, HIGH #4 collector hardening, MEDIUM #5 Compose build order) were not touched; the Makefile and collector were consumed as they landed.
