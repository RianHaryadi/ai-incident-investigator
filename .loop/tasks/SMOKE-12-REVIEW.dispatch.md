# SMOKE-12-REVIEW — Independent review commits Step 1 and Step 2

Load FIRST through Hermes Brain MCP when available:
- `hermes-brain_hermes_skill_get(name="requesting-code-review")`
- `hermes-brain_hermes_skill_get(name="database-backed-feature-development")`

## Scope
Read-only independent acceptance review of commits:
- Step 1: `3c02553 feat: link incidents to tickets via 0005_incident_ticket_ref`
- Step 2: `a4c2e48 feat: smoke monitoring registry with validated YAML loader`

## Allowed writes
- `.loop/tasks/SMOKE-12-REVIEW.review.md` only.

## Forbidden
No source/test/config edits, DB mutation, commit/stage/stash/reset, push/deploy, secrets, live pilot HTTP, or Hermes-Office access. Ignore unrelated modified/untracked files.

## Acceptance review
Step 1:
- revision/down_revision exact; nullable VARCHAR lengths; partial index predicate; model/schema/service mapping; upgrade+downgrade tested.
Step 2:
- schema fields/enums/defaults/nullable team; strict validation; at least one of expect_json/expect_contains; pilot services exact URLs/assertions/version path; Hermes TODO comment; Settings tier interval/failure defaults; config shipped in image.
- Check no secret, unsafe YAML load, or false-positive validation hole.

Run only safe focused gates; DB migration test may run only through existing disposable test setup. Current known gate already passed: migration 4 tests; registry 13 tests. Independently rerun if environment permits.

## Artifact
First line exactly `VERDICT: PASS` or `VERDICT: FAIL`, then:
- `SKILLS LOADED`
- `COMMITS REVIEWED`
- `EVIDENCE`
- `ISSUES`
- `COVERAGE LIMITS`
Print `REPORT_READY: .loop/tasks/SMOKE-12-REVIEW.review.md`, then end turn.
