# FOLLOWUP-3-AUDIT — dead-man URL

Read-only audit. Load `systematic-debugging` and `test-driven-development` first through Hermes Brain MCP.

Allowed write only `.loop/tasks/FOLLOWUP-3-AUDIT.result.md`. No source edits/git mutation/network/deploy/push/secrets/shared-prod DB/Hermes-Office.

Audit current smoke runner cycle semantics and settings/env propagation. Design minimum implementation for `SMOKE_DEADMAN_URL`:
- empty/unset disabled;
- one best-effort request per successful runner cycle only;
- define successful cycle precisely (probe/metrics cycle completed; do not ping if run_cycle raised; decide behavior if metric POST returns false and justify from current function signatures);
- short timeout;
- never print full URL/query token, request headers, or response body;
- HTTP/network failure never exits loop;
- method choose GET unless repo pattern demands POST;
- local/prod Compose propagation and `.env.example` only if required.

Find exact files/tests, injection seams using MockTransport, and logging assertions. Ensure no pilot calls. Include file:line current call path and proposed minimal diff. Artifact first line `STATUS: done`, sections CURRENT PATH / DECISION / FILES / TESTS / RISKS. Print REPORT_READY then end.