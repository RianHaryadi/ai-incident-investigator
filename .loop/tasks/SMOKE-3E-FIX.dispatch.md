# SMOKE-3E — remove duplicate heartbeat default

Exact tiny fix. No discovery.

Owned:
- `scripts/run_scheduler.py`
- `apps/api/tests/test_scheduler_heartbeat.py` only if needed
- `.loop/tasks/SMOKE-3E-FIX.result.md`

Requirement: `SMOKE_HEARTBEAT_STALE_SECONDS` env remains supported, but fallback default must come from existing `Settings.model_fields["smoke_heartbeat_stale_seconds"].default`, not literal `900`. Do not construct full Settings or trigger production gate. Use same source-of-truth pattern as `SmokeRunnerSettings`. Add focused test if current suite does not prove fallback. Run heartbeat tests. No other edits/git/deploy.

Artifact first line STATUS, evidence, end.