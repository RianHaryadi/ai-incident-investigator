TASK: Round 3 poin 4 — warn invalid VersionStore state

WAJIB load `test-driven-development` FIRST. Audit complete; read `.loop/tasks/ROUND3-4-AUDIT.result.md`. Branch `feat/smoke-monitoring`. Shared dirty tree; preserve unrelated files including apps/api/uv.lock. No push/deploy/external HTTP.

Owned only:
- apps/api/app/smoke/probe.py
- apps/api/tests/test_smoke_probe.py
- .loop/tasks/ROUND3-4.result.md

Exact design:
- Use project logger: `from app.core.logging import get_logger`; module logger.
- Malformed JSON warning exact: `Smoke version state ignored: invalid JSON`.
- Valid non-dict warning exact template: `Smoke version state ignored: expected JSON object, got %s` with type name.
- Never log path, raw content, decoded value, key/version, exception message, traceback, byte count.
- Missing file and valid object silent.
- `_loaded` semantics mean at most one warning per store instance; baseline rewrite/atomic save unchanged.

Strict TDD RED first with caplog: malformed JSON warning and secret/path absent; parameterized list/null/string/number/bool exact warning and one warning despite get+set; missing file silent; valid object silent. RED must fail because messages absent.

Run focused probe tests, `make test` full green, `make build`. Commit exact owned files only; never .loop/unrelated. Message `fix: warn on invalid smoke version state`. Artifact STATUS done|blocked + SKILLS / FILES / COMMIT / BEHAVIOR / RED-GREEN / GATES / ASSUMPTIONS. Print REPORT_READY and end.