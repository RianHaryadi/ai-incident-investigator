TASK: Read-only audit Round 2 poin 3 — per-check isolation

WAJIB load `test-driven-development` FIRST. Only writable file `.loop/tasks/ROUND2-3-AUDIT.result.md`. No source/test/git mutation, no DB/network/deploy/push.

Trace current run_cycle per-check loop. Design smallest behavior so exception from `_probe` OR `handle_version` for one check does not abort remaining checks/metrics in same cycle. Decide how failed exceptional check is represented in metric output without inventing a new reason outside current closed reason set, or whether it is omitted; choose contract consistent with user phrase "metric check lain". Logs must contain only check identifier if safe plus exception TYPE name, never str(exc), URL/body/token. Test map: first check probe raises and second still metric; first handle_version raises and second still metric; log secret exception message absent; batch still posted once. Identify exact files.

Artifact first line STATUS: done|blocked; sections SKILLS LOADED / CURRENT / DECISION / TEST MAP / FILES / RISKS. Print REPORT_READY and end turn.