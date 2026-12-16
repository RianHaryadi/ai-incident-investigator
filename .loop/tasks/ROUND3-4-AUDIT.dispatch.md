TASK: Round 3 poin 4 — audit VersionStore invalid-state warning

WAJIB load `test-driven-development` FIRST. Read-only audit. Only writable file `.loop/tasks/ROUND3-4-AUDIT.result.md`. No source/test/git mutation.

Inspect VersionStore.load and project logging style. Design minimum warning for malformed JSON and valid non-dict JSON. Missing file is normal, no warning. Warning must not log path if path could be sensitive? Decide; must never log raw file contents. Prefer existing print/logging convention. Specify exact stable message(s), whether exception type allowed, and capsys tests. Existing baseline rewrite behavior unchanged. No implementation.

Artifact first line STATUS: done|blocked; sections CURRENT / DECISION / TEST MAP / FILES / RISKS. Print REPORT_READY and end turn.