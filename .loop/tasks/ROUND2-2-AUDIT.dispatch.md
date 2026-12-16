TASK: Read-only audit Round 2 poin 2 — heartbeat/dead-man throttle

WAJIB load `test-driven-development` FIRST. Only writable file `.loop/tasks/ROUND2-2-AUDIT.result.md`. No source/test/git mutation, no DB/network/deploy/push.

Audit current Settings, SmokeRunnerSettings, run_cycle/run_forever, heartbeat metric and deadman call. Design minimum exact change for both throttled independently of tier schedule, default 30 seconds sourced from Settings. Clarify whether one shared interval setting or separate settings best matches request; choose minimum. Define fake-clock state structure and behavior at t=0, t=5, t=29, t=30, metric ingest failures, deadman failures, empty URL. Ensure heartbeat and deadman throttles independent and deadman still only after successful metric ingest. Identify exact owned files/tests and any interaction with due schedule. Include file:line.

Artifact first line STATUS: done|blocked; sections SKILLS LOADED / CURRENT / DECISION / TEST MAP / FILES / RISKS. Print REPORT_READY and end turn.