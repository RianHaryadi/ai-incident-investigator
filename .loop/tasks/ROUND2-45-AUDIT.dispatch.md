TASK: Read-only audit Round 2 poin 4+5 — VersionStore type + metric retention

WAJIB load `test-driven-development` FIRST. Only writable file `.loop/tasks/ROUND2-45-AUDIT.result.md`. No source/test/git mutation, no DB/network/deploy/push.

Poin 4: trace VersionStore.load. Confirm JSON list/scalar currently crashes at `.items()`. Specify minimum test and fix: any valid JSON non-dict treated empty, then first version baseline overwrites state without deployment.

Poin 5: search production code, migrations, scheduler/jobs, scripts, and docs for retention/cleanup/pruning of MetricPoint/metric_points. Distinguish scenario/eval cleanup from production retention. If absent, do NOT implement. Report exact model/table/migration, insert path, indexes, growth rate driver, and practical proposal (retention days config + batched scheduled delete/index), assumptions only. Include file:line evidence.

Artifact first line STATUS: done|blocked; sections SKILLS LOADED / VERSIONSTORE CURRENT+TEST+FIX / RETENTION FINDING / GROWTH LOCATION / PROPOSAL / ASSUMPTIONS. Print REPORT_READY and end turn.