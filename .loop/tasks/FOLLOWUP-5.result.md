STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.
- Read CLI sections of `.loop/tasks/FOLLOWUP-45-AUDIT.result.md`; no broad re-audit.

## FILES CHANGED

Committed exact owned paths only:
- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`

Artifact only, not committed:
- `.loop/tasks/FOLLOWUP-5.result.md`

Unrelated shared-tree files preserved.

## COMMIT

```text
d346461 feat: add read-only smoke check mode
```

Commit contains exactly 2 owned source/test files. No `.loop/*` or unrelated file committed. No push/deploy.

## BEHAVIOR

Exact command supported:

```bash
python -m scripts.run_smoke --once --no-ingest --registry <safe-registry>
```

Behavior:
- `--no-ingest` without `--once` fails in argument parsing with exit 2 and `--no-ingest requires --once`, before settings/registry/state/client/network work.
- Read-only cycle probes every service/check once in registry order through existing `_probe` and `probe_check`, retaining retry, timeout, redirect, and body assertion semantics.
- Stable line per final check result:
  `service=... environment=... check=... status=PASS|FAIL reason=-|<closed-reason> duration_ms=<integer>`.
- Exit 0 when every final result passes; exit 1 when any fails.
- No heartbeat/metric generation or API ingest POST.
- No deployment/detection/deadman call.
- No `VersionStore` construction in no-ingest branch; state path is not read, created, written, or replaced.
- Response version extraction remains harmless: no version handling/state/deployment occurs.
- Output excludes URL, body, headers, ingest secret, and result detail.
- Normal `--once`, `run_cycle`, `run_forever`, scheduling, state, deployment, and ingest behavior unchanged.

Tests use only temporary registries with `.invalid` hosts and `httpx.MockTransport`; no shipped/pilot registry or external HTTP.

## RED-GREEN

RED after adding initial contract tests:

```text
ImportError: cannot import name 'run_read_only_cycle' from 'scripts.run_smoke'
1 error during collection
```

A later test caught the initial client monkeypatch fixture error and was fixed without production-code workaround:

```text
AttributeError: 'ClientContext' object has no attribute 'request'
AttributeError: 'ClientContext' object has no attribute 'close'
1 failed
```

GREEN focused runner file:

```text
...............................                                          [100%]
31 passed in 0.59s
```

Coverage includes:
- invalid combination exit 2;
- Hermes + Contentflow temporary checks, ordered PASS lines;
- mixed PASS/FAIL output and reasons;
- retry attempts retained (3 calls with retries=2);
- absent state parent stays absent;
- existing sentinel bytes unchanged despite changed response version;
- only GET probe requests, no API host request;
- secret/URL/body absent from output;
- normal runner compatibility through existing tests.

## GATES

`make test` — complete green run:

```text
Backend: 364 passed, 3 skipped, 1 warning in 119.24s
Frontend: 3 files passed, 14 tests passed in 2.70s
```

Warning is existing Starlette/httpx deprecation.

`make build`:

```text
Image ai-incident-investigator-api Built
exit 0
```

Scoped formatting:

```text
git diff --check -- scripts/run_smoke.py apps/api/tests/test_smoke_runner.py
exit 0
```

Post-commit owned status clean.

## ASSUMPTIONS

- Read-only mode still performs target probes by design; caller supplies registry. Tests never use production registry.
- PASS/FAIL exit behavior applies only to `--once --no-ingest`; normal `--once` keeps reporting-oriented exit behavior.
- Duration is measured runtime integer, so field order/format is deterministic while numeric value varies.
- Existing equality/assertion behavior includes recursive dict subset from Point 4 commit.
- No external HTTP, pilot call, shared/prod DB, push, deploy, or Hermes-Office access.
