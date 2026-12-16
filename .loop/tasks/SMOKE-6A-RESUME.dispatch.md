# SMOKE-6A resume after approval cancellation

Continue current partial work from `.loop/tasks/SMOKE-6A-FIX.dispatch.md`. Do NOT restart, revert, copy baseline, stash, use `git show`, write `/tmp`, or mutate source to prove RED. Existing RED failures already count. Preserve current `scripts/run_scenario.py`, scenario, and tests exactly; inspect current files only.

Approval was canceled because attempted `/tmp` + `git show` baseline operation was outside safe workflow. It is not permission to retry another form.

Finish remaining implementation/tests in OWN files only:
- `scripts/run_scenario.py`
- `scenarios/bad_deploy.yaml`
- `apps/api/tests/test_scenario_bad_deploy.py`
- `.loop/tasks/SMOKE-6A-FIX.result.md`

Reconcile sibling landed contracts now present:
- strict collector `/events` body `{"events":[...]}`;
- Make passes `--collector-url http://alert-collector:8099`;
- collector validates create/update/resolve events.

Run focused tests using existing built container; rebuild first if current source is copied into image. No full suite needed. Run scoped diff check. Write required result artifact with actual partial RED and GREEN evidence. No git command at all, no external path, no approval-triggering chain, no git action/deploy/external HTTP/secrets/shared-prod DB/Hermes-Office. End after REPORT_READY.