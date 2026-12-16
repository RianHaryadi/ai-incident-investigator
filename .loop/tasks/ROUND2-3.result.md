STATUS: done

## SKILLS LOADED

- `test-driven-development` — loaded first through Hermes Brain MCP. Applied RED→GREEN with MockTransport and safe-log assertions.
- Audit handoff read: `.loop/tasks/ROUND2-3-AUDIT.result.md`.

## FILES CHANGED

Committed product files only:

- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`

No `.loop/*` or unrelated dirty files staged/committed.

## COMMIT

```text
db1a744 fix: isolate smoke check failures
```

No push/deploy/external or pilot HTTP.

## BEHAVIOR

- Each check's `_probe()` and `handle_version()` now run inside a narrow
  `try/except Exception` boundary.
- One check exception logs only:
  `service=<id> environment=<id> check=<id> error=<exception type>`.
- Exception message, URL, query token, headers, body, repr, and traceback are
  never logged.
- Exceptional check is omitted from `results` and metric output.
- Remaining checks continue and contribute normal metrics.
- One metric batch still posts for the cycle, including heartbeat-only points
  when heartbeat is due and all checks fail.
- Existing dead-man ping remains gated on successful metric POST and runs when
  sibling work succeeds; batch/dead-man failures remain cycle-level behavior.
- No new probe failure reason was invented.

## RED-GREEN

RED focused run before implementation:

```text
ImportError: cannot import name 'ping_deadman' from 'scripts.run_smoke'
```

After the per-check tests were present and implementation landed, the focused
suite exposed one existing expectation that still required cycle-level raising.
The fixed contract requires swallowing the check exception, so test was updated
to assert heartbeat batch posting and no cycle abort. Final focused GREEN:

```text
44 passed, 1 warning in 4.34s
```

Coverage includes:

- `_probe` first check raises, sibling metrics posted once
- `handle_version` first check raises, sibling metrics posted once
- secret-bearing exception message absent from logs
- only existing metric reasons appear; exceptional check omitted
- all checks fail → heartbeat-only batch
- sibling success → existing dead-man ping after successful batch

## GATES

Full `make test`:

```text
385 passed, 3 skipped, 1 warning in 119.32s (0:01:59)
frontend: 3 test files, 14 tests passed
```

`make build`:

```text
exit 0
Image ai-incident-investigator-api Built
```

## ASSUMPTIONS

- Unexpected per-check exceptions are not classified as transport failures;
  omission avoids fabricating `timeout` or `connect_error`.
- Heartbeat-only cycles preserve existing throttling semantics. If heartbeat is
  throttled/not due, an all-exception cycle may have no batch, as specified.
- Catch remains limited to one check; registry iteration, metric batching,
  metric POST, and dead-man failures retain cycle-level behavior.

REPORT_READY: .loop/tasks/ROUND2-3.result.md
