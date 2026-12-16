# SMOKE-3-REREVIEW — verify every prior FAIL issue

Continue your prior review. Read `.loop/tasks/SMOKE-3-REVIEW.review.md` and fix artifacts `SMOKE-3C-FIX.result.md`, `SMOKE-3D-FIX.result.md`, `SMOKE-3E-FIX.result.md`. Do not repeat areas already verified clean unless needed for regression.

Load `requesting-code-review` first if context lost.

Allowed write only `.loop/tasks/SMOKE-3-REREVIEW.review.md`. No source edits, git mutation, live pilots, deploy/push, secrets, Hermes-Office.

Verify current code empirically:
1. ISSUE 1: build current runtime image; fresh disposable named volume; uid non-root; VersionStore write by container 1 and read same value by container 2. Run new regression with `SMOKE_RUNTIME_TEST_IMAGE`.
2. ISSUE 2: current runtime image starts `python -m scripts.run_smoke --once` under APP_ENV=production with only ingest key and synthetic local registry/state/API endpoint, no DB/operator/LLM/alert credentials; no ProductionConfigError. Do not contact pilots.
3. ISSUE 3: no-service-due cycle emits heartbeat but no check result metrics.
4. ISSUE 4: missing heartbeat startup grace; stale point immediate alert; transition latch/rearm.
5. ISSUE 5: fallback comes from Settings field default, no Settings construction.
6. ISSUE 6: InvalidURL -> connect_error.
7. Run combined Step 3 tests including real volume test, prod checker, compose config safe placeholders, runtime import/startup, git diff check. Inspect whether any new logic/security error appeared.
8. Full suite evidence may rely on fresh worker result only if you independently run at least combined tests and inspect current source; prefer rerun full backend if budget permits.

Artifact first line `VERDICT: PASS` or `VERDICT: FAIL`, then evidence/issues/coverage limits. On first decisive FAIL stop and write. Print REPORT_READY and end.