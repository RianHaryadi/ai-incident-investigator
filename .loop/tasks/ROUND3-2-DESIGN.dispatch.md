TASK: Round 3 poin 2 — DESIGN ONLY probe exception observability

WAJIB load `test-driven-development` FIRST. Read-only source audit. Only writable file `.loop/tasks/ROUND3-2-DESIGN.result.md`. No code/test/git/DB/network/deploy/push mutation.

User explicitly requires proposal and approval before implementation. Compare two concrete designs:
A) Add `internal_error` to ProbeResult failure reasons, emit normal `smoke_check_failed=1` so consecutive failure detection counts it.
B) Keep probe metric contract closed; add separate runner-internal metric/counter and only convert to incident after N consecutive internal errors (specify persistence/state needed).

Trace exact impact file:line through:
- probe reason validation/metric labels
- smoke detection consecutive failure query/evaluation/fingerprint/severity
- incident creation, repeat behavior, ticket provider invocation and dedupe
- alert/ticket payload reason/evidence visibility
- state/restart behavior and false-positive/false-negative risks.

Provide recommendation, smallest diff, exact N/default/config, files/tests, migration need/no-need, and operational trade-off. No implementation. Artifact first line STATUS: done|blocked; sections CURRENT PATH / OPTION A / OPTION B / RECOMMENDATION / DETECTION IMPACT / TICKET IMPACT / FILES / TESTS / OPEN DECISION. Print REPORT_READY and end turn.