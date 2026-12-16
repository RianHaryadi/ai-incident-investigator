# FOLLOWUP-2-AUDIT — critical smoke detection latency

Read-only audit. Load `test-driven-development` and `systematic-debugging` first through Hermes Brain MCP.

Allowed write only `.loop/tasks/FOLLOWUP-2-AUDIT.result.md`. No source edits, git mutation, tests that write repo/DB, deploy/push/external HTTP/secrets/shared-prod DB/Hermes-Office.

Trace exact production path from smoke failure HTTP result through metric ingest to incident persistence and notification. Provide file:line for:
- runner probe + metric POST;
- telemetry endpoint/repository persistence;
- who invokes `/api/v1/detection/run`;
- scheduler loop defaults and Compose production/local values;
- smoke critical interval/failure threshold;
- detection query window and rule evaluation;
- incident creation/alert call.

Calculate worst/typical latency after failure-to-N under current defaults. Identify smallest option guaranteeing critical incident about <=2 minutes after failure N, without changing detection cadence/rules for other metric rules. Prefer a smoke-triggered detection call from runner only after a critical failed result is successfully ingested, rate/dedupe bounded; compare against globally reducing scheduler interval and separate second scheduler. State exact trade-off/load and file ownership for implementation/tests. Validate auth requirement and avoid triggering detection before metric persistence. Audit existing APIs/tests; no guesses.

Artifact first line `STATUS: done`; sections PATH, CURRENT LATENCY, RECOMMENDATION, TEST MAP, ASSUMPTIONS. Print REPORT_READY then end.