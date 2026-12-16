STATUS: done

## JSON CURRENT

Skills loaded first through Hermes Brain MCP:
- `systematic-debugging`
- `test-driven-development`

Current implementation: `apps/api/app/smoke/probe.py:103-113`.

```python
def _json_matches(body, expected):
    if not isinstance(body, dict): ...
    for key, value in expected.items():
        if key not in body: ...
        if body[key] != value: ...
```

Observed current behavior from direct read-only calls:

```text
body={'status':'ok','app':'Hermes Office','timestamp':'2026'}
expected={'status':'ok'}
=> (True, '')

body={'database':'ok','disk':'ok','telegram':'ok','memory':'ok','uptimeSeconds':123}
expected={'database':'ok'}
=> (True, '')

body={'meta':{'status':'ok','timestamp':'2026'}}
expected={'meta':{'status':'ok'}}
=> (False, "key 'meta' is {...}, expected {'status': 'ok'}")

body={'items':[{'status':'ok','extra':1}]}
expected={'items':[{'status':'ok'}]}
=> False
```

Conclusions:
- Top-level expected dict already subset-matches: extra body keys ignored.
- Nested expected dict is compared by Python dict equality, so nested extra keys currently fail.
- Lists are compared by exact Python equality: same length/order/content required; no list subset or recursive element matching.
- Scalars use Python equality. Relevant caveat: Python treats `1 == True`; if strict JSON type equality matters, test and decide separately. User requirement only asks scalar values compared correctly, so preserve existing equality unless product explicitly requires type-strict JSON semantics.
- `_evaluate_body` decodes JSON then delegates to `_json_matches`: `apps/api/app/smoke/probe.py:116-128`.

## JSON DECISION

Minimum change: make `_json_matches` recursively compare dictionaries only.

Recommended internal helper contract:

```python
def _json_subset(actual: Any, expected: Any, path: str = "") -> tuple[bool, str]:
    if isinstance(expected, dict):
        if not isinstance(actual, dict): fail
        for key, expected_value in expected.items():
            if key not in actual: fail
            recurse(actual[key], expected_value, child_path)
        return True, ""
    if actual != expected: fail
    return True, ""
```

Semantics:
- Dict expected: recursive subset at every dict level; actual may contain arbitrary extra keys.
- Scalar expected: exact existing equality comparison.
- List expected: exact whole-list equality, including order, length, nested object extras. Do not recursively subset-match list elements. No existing contract promises list recursion, and introducing it creates ambiguous list matching semantics.
- If expected is dict but actual is not dict: fail with path/type detail.
- Error detail should include dotted path (`meta.status`, `checks.api`) for useful diagnostics, while existing top-level phrases may be preserved where tests pin them.

Likely files for implementation:
- `apps/api/app/smoke/probe.py`
- `apps/api/tests/test_smoke_probe.py`

No registry schema change needed: `expect_json` already accepts nested JSON dictionaries.

## JSON TESTS

Add focused tests to `apps/api/tests/test_smoke_probe.py`, using `httpx.MockTransport` through real `probe_check` where possible:

1. Hermes top-level extra keys pass:
   - expected: `{"status": "ok"}`
   - actual: `{"status":"ok","app":"Hermes Office","timestamp":"2026-12-03T00:00:00Z"}`
   - assert `passed is True`.

2. Contentflow top-level extra keys pass:
   - expected: `{"database": "ok"}`
   - actual: `{"database":"ok","disk":"ok","telegram":"ok","memory":"ok","uptimeSeconds":123}`
   - assert pass.

3. Nested subset pass:
   - expected: `{"health":{"database":"ok"}}`
   - actual: `{"health":{"database":"ok","disk":"ok","memory":{"status":"ok"}},"timestamp":"..."}`
   - assert pass.

4. Deep nested subset pass:
   - expected: `{"health":{"memory":{"status":"ok"}}}`
   - actual nested object includes extra `usedMb`, `totalMb`.

5. Nested missing key fails:
   - expected `health.database`; actual has `health.disk` only.
   - assert `REASON_ASSERTION_FAILED`; detail mentions `health.database`.

6. Nested wrong scalar fails:
   - expected `health.database == "ok"`; actual `"down"`.
   - assert detail names path and both values.

7. Expected nested dict versus actual scalar/list fails cleanly, no exception.

8. Lists remain exact:
   - equal scalar list passes.
   - reordered/different-length list fails.
   - actual list item with extra dict key fails against expected list item. This pins “no recursive list subset”.

9. Existing top-level missing/wrong key behavior stays green.

TDD loop:

```bash
pytest tests/test_smoke_probe.py -q
```

RED must specifically show nested extra-key case failing; top-level Hermes/Contentflow tests should already pass and serve as compatibility checks, not RED proof.

## CLI CURRENT

Current parser/main: `scripts/run_smoke.py:346-400`.

- Options: `--api-url`, `--registry`, `--state`, `--once`.
- `--once` loads settings and registry, constructs `VersionStore(Path(args.state))`, creates `httpx.Client`, then calls normal `run_cycle` once.
- Normal `run_cycle`: `scripts/run_smoke.py:252-310`.
  1. Creates heartbeat points.
  2. Probes due checks through `_probe` / `probe_check` with configured retry/assertion behavior.
  3. Calls `handle_version`, which reads/writes `VersionStore` and may POST deployment plus re-probe: `scripts/run_smoke.py:204-249`.
  4. Converts results to metric points.
  5. POSTs metrics to ingest API.
- Thus current `--once` is not read-only; it can read/write state, POST deployment, and POST metrics/heartbeat.
- Runner itself does not call detection or scheduler deadman. “No detection/deadman posts” is satisfied by not adding any such call and by ensuring no API host requests occur in no-ingest mode.

## CLI DECISION

Add `--no-ingest`, valid only with `--once`.

Exact behavior:

```bash
python -m scripts.run_smoke --once --no-ingest --registry /tmp/services.yaml
```

1. Parse arguments.
2. If `--no-ingest` and not `--once`: parser fail-fast (`parser.error`), exit 2, stderr concise. No registry read, state touch, client request, or loop start.
3. Load settings and supplied registry normally.
4. Create HTTP client (or inject client in tests) and execute one read-only probe cycle.
5. Probe each registry check once according to normal retry policy. “One cycle” means each service/check eligible in a fresh cycle; no scheduling suppression needed.
6. Do not instantiate `VersionStore`; do not read/check/create parent state directory; ignore `--state` operationally.
7. Do not call `handle_version`; version extraction may occur inside probe result but causes no deployment/state action.
8. Do not create/post heartbeat or metric points.
9. Do not POST any URL. Only requests are check methods to registry target URLs.
10. Print exactly one deterministic line per check in registry order.
11. Exit 0 when every check passes; exit 1 when one or more checks fail. Argument/registry errors retain exit 2/1 existing conventions as appropriate.

Recommended output, stable and secret-safe:

```text
service=<service> environment=<environment> check=<check> status=PASS reason=- duration_ms=<n>
service=<service> environment=<environment> check=<check> status=FAIL reason=bad_status duration_ms=<n>
```

Rules:
- Field order fixed as above.
- Use registry service/environment/check identifiers only; never URL, response body, headers, tracebacks, ingest key, ticket/operator/Telegram values.
- `reason=-` on pass; closed reason enum on failure.
- Duration integer from `ProbeResult.duration_ms`.
- One line per final result after retries, not one per attempt.
- Output order: registry service order, then check order.

## CLI FILES

Minimum implementation files:
- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`

No need to change:
- `apps/api/app/smoke/probe.py` for CLI flow (JSON recursive fix is separate Part 4).
- `VersionStore`.
- Compose, registry, scheduler, detection, alerting, API endpoints.

Refactor seam:

```python
def run_read_only_cycle(client, registry, settings) -> list[ProbeResult]:
    results = []
    for service in registry.services:
        for check in service.checks:
            results.append(_probe(client, service, check, settings))
    return results
```

Then a tiny formatter:

```python
def format_result(result: ProbeResult) -> str: ...
```

Main branch:

```python
if args.no_ingest:
    results = run_read_only_cycle(...)
    for result in results: print(format_result(result))
    return 0 if all(r.passed for r in results) else 1
```

Normal `run_cycle`, `run_forever`, `handle_version`, scheduling, ingest, and state behavior remain untouched.

Testing seam recommendation: add optional `client`/client-factory parameter to a small command function rather than monkeypatching global `httpx.Client`, if minimum diff stays small. `main()` can remain wrapper that opens real client. Do not add dependency.

## CLI TESTS

Use only temp registry with `.invalid`/synthetic URLs and `httpx.MockTransport`; never load shipped `config/services.yaml` or contact pilot URLs.

Add to `apps/api/tests/test_smoke_runner.py`:

1. Parser invalid combination:
   - `parse_args(["--no-ingest"])` should raise `SystemExit(2)` or command wrapper return 2.
   - Assert stderr states `--no-ingest requires --once`.
   - Assert registry/state paths not touched and transport receives zero calls.

2. Read-only pass:
   - Temp registry with two checks; MockTransport returns matching JSON.
   - Run command seam with `--once --no-ingest`.
   - Assert exit 0.
   - Assert exactly two probe requests to synthetic hosts/paths.
   - Assert zero requests to `/api/v1/telemetry/metrics`, `/api/v1/deployments`, `/api/v1/detection/run`, and any heartbeat/deadman endpoint.
   - Assert two PASS lines in registry/check order.

3. Read-only mixed pass/fail:
   - One 200 matching JSON; one 503 or assertion mismatch.
   - Set retries 0 in injected settings/environment to keep one request each.
   - Assert exit 1.
   - Assert PASS and FAIL lines, failure reason exact (`bad_status` or `assertion_failed`), duration field numeric.

4. Retry behavior preserved:
   - MockTransport fails twice then passes; configured retries 2.
   - Assert three probe calls, one final PASS output line, exit 0.

5. State file absent:
   - Pass `--state <tmp>/nested/versions.json` where parent does not exist.
   - After read-only run, assert file and parent remain absent.

6. State file unchanged:
   - Prewrite sentinel bytes to state path.
   - Probe response includes changed `version` and registry has `version_json_path`.
   - Assert bytes unchanged; zero deployment requests.

7. No ingest API calls even if `--api-url` points to a recorder host and `INGEST_API_KEY` is set.
   - Assert recorder saw only registry probe hosts and no secret appears in stdout/stderr.

8. Output determinism:
   - Inject/freeze probe duration if needed, or assert stable field order and numeric duration rather than exact wall-clock number.
   - Assert no URL/body/header/secret text in lines.

9. Normal compatibility:
   - Existing `--once` test/path still calls normal `run_cycle`, writes baseline state for a versioned successful probe, and posts heartbeat/metrics.
   - Existing `run_cycle`, deployment, retry, heartbeat tests remain unchanged/green.

Suggested focused commands after implementation:

```bash
pytest tests/test_smoke_probe.py -q
pytest tests/test_smoke_runner.py -q
```

## CLI RISKS

- Do not implement no-ingest as “call `run_cycle` with a fake API URL”: `handle_version` still touches state and metrics/deployment code still executes.
- Do not merely suppress `post_metrics`; version changes can still POST deployments and state baseline writes still occur.
- Do not instantiate `VersionStore` before branching; constructor currently appears side-effect-free, but requirement is stronger: no state path read/write/touch. Branch first.
- Do not print `ProbeResult.detail`: it may contain expected content strings or operational response detail. Print closed `reason` only.
- MockTransport routes by request host/path; explicitly fail test on any API host request. A canned 200 for every URL can hide accidental ingest.
- `--once --no-ingest` still performs target probes by design. User must supply a safe registry; tests must always use temp registry and synthetic MockTransport.
- Exit-code choice should be pinned: recommended 0 all pass, 1 any check failure, 2 invalid arguments. Existing `--once` returns 0 even when a probe fails because it is reporting telemetry; changing normal behavior would be a regression.
