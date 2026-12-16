FOLLOWUP Round 3 poin 4 — fix order-dependent warning test, keep one commit

WAJIB load `systematic-debugging` + `test-driven-development`. Current HEAD `1238b7a` is poin 4 and not pushed. Orchestrator final `make test` repeatedly reproduces six caplog failures: warnings absent after earlier tests. Diagnose global logger mutation/order. Do not dismiss/rerun blindly.

Owned only:
- apps/api/app/smoke/probe.py
- apps/api/tests/test_smoke_probe.py
- exact test/fixture file that disables `app.smoke.probe` or logging globally, ONLY if root cause proven
- .loop/tasks/ROUND3-4-FIX.result.md

Requirements:
1. Find predecessor test/order that leaves logger disabled/propagate false/handlers altered. Reproduce smallest ordered subset.
2. Warning must work in production regardless of unrelated logger state expected under configure_logging. Tests must restore any global mutation they own. Fix root cause, not caplog assertion weakening.
3. Add regression ordered test or fixture cleanup proving repeated/full-suite capture.
4. Focused + ordered subset + full `make test` green, `make build` green.
5. User demands one commit per point. Since poin-4 commit is current HEAD, local, unpushed, amend `1238b7a` rather than creating second commit. Verify new HEAD still message `fix: warn on invalid smoke version state`, exact owned files only. Do not touch earlier commits. No push/deploy.
6. Artifact STATUS + ROOT CAUSE / FILES / AMENDED COMMIT / RED-GREEN / GATES. Print REPORT_READY and end.