# SMOKE-3 retry — execute, no rediscovery

Prior turn stalled on provider API retry and made no owned-file diff. Resume original `.loop/tasks/SMOKE-3.dispatch.md` now.

Rules:
- Read original brief once, then execute it. Do not repeat broad repository discovery.
- Existing untracked `apps/api/app/smoke/probe.py` predates prior turn; keep and finish it.
- Strict owned-file list and TDD/gates/artifact contract from original brief remain unchanged.
- Do not touch any `SMOKE-*-AUDIT.result.md`; auditors own those.
- If provider fails again, immediately write `.loop/tasks/SMOKE-3.result.md` with `STATUS: blocked`, exact failure, existing diff state, then end. Do not retry 10 times.
- No commit/stage/push/deploy.

Execute now. Final output marker: `REPORT_READY: .loop/tasks/SMOKE-3.result.md`.
