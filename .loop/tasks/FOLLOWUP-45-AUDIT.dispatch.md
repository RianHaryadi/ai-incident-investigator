# FOLLOWUP-4/5-AUDIT — recursive JSON subset and no-ingest CLI

Read-only audit. Load `systematic-debugging` and `test-driven-development` first through Hermes Brain MCP.

Allowed write only `.loop/tasks/FOLLOWUP-45-AUDIT.result.md`. No source edits/git mutation/network/deploy/push/secrets/shared-prod DB/Hermes-Office.

Part 4:
- Inspect `_json_matches` and prove current top-level extra-key behavior.
- Determine current nested dict/list semantics. User requires nested expected dictionaries subset-match recursively; extra keys ignored at every dict level; scalar/list values compared correctly unless existing contract says recursive list matching.
- Map exact tests for Hermes payload `{status:ok, app:Hermes Office, timestamp:...}` and Contentflow payload `{database:ok,disk:ok,telegram:ok,memory:ok,uptimeSeconds:123}`, plus nested pass/fail.

Part 5:
- Inspect current `--once`; design exact minimum `--once --no-ingest` behavior: one cycle, print each check name/pass-fail/reason/duration, no API posts of metrics/deployments/detection/deadman, no VersionStore read/write or state path touch. Probe target URLs still come from supplied registry, but tests MUST use temp registry + MockTransport; never pilot URLs.
- Decide invalid combination `--no-ingest` without `--once` fail-fast.
- Identify refactor seam so normal runner behavior unchanged: read-only cycle or flags that bypass `handle_version`, state, and all API writes while still using probe retry/assertion behavior.
- Output format deterministic and secret-safe. Map tests including state file nonexistence/unchanged, zero API ingest requests, pass/fail lines, exit code.

Artifact first line `STATUS: done`; sections JSON CURRENT/DECISION/TESTS and CLI CURRENT/DECISION/FILES/TESTS/RISKS. Print REPORT_READY then end.