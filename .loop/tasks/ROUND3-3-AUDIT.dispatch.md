TASK: Round 3 poin 3 — audit throttle time overwrite

WAJIB load `test-driven-development` FIRST. Read-only audit. Only writable file `.loop/tasks/ROUND3-3-AUDIT.result.md`. No source/test/git mutation.

Inspect `run_cycle`: `current = now()` before heartbeat throttle is overwritten inside service loop then reused for heartbeat/deadman `next_at`. Prove bug with fake-clock sequence where now() changes per call and multiple services. Define minimal fix: immutable `cycle_now` for throttle decisions/updates, per-service `service_now` only for tier due schedule. Specify RED test values and exact expected next_at. Identify files. No implementation.

Artifact first line STATUS: done|blocked; sections CURRENT / BUG / FIX / RED TEST / FILES / RISKS. Print REPORT_READY and end turn.