VERDICT: FAIL

# SMOKE-4-REVIEW — independent acceptance review of the `smoke_check_failed` detection rule

Read-only review of the current uncommitted Step 4 diff. No source/test/config edit, no
git mutation, no live pilot HTTP, no deploy/push, no secret read or printed, no
shared/prod DB access, no Hermes-Office. Only this artifact was written. Adversarial
probes ran inside the disposable compose test database (the repo's own `migrated_database`
/ `clean_tables` fixtures, which truncate all domain tables per test).

## SKILLS LOADED

| Skill | Source | Status |
|---|---|---|
| `requesting-code-review` | Hermes Brain MCP `hermes_skill_get` → `software-development/requesting-code-review/SKILL.md` (v2.1.1) | loaded (full body) |
| `database-backed-feature-development` | Hermes Brain MCP `hermes_skill_get` → `software-development/database-backed-feature-development/SKILL.md` | loaded (payload exceeded the inline token limit; saved to the tool-result file and read from there — audit-only report shape, Procedure, Implementation gates) |
| `security-audit` | Hermes Brain MCP (loaded in the prior review turn of this session) | carried over; not re-fetched (no context loss) |

Applied: fail-closed verdict; every FAIL claim re-verified in code **and** reproduced
empirically before reporting; secret hygiene (env var names only, never values).

## FILES REVIEWED

In scope (Step 4 diff):

- `apps/api/app/services/detection.py` — modified
- `apps/api/app/services/correlation.py` — modified
- `apps/api/app/core/config.py` — modified
- `apps/api/tests/test_smoke_detection.py` — new (15 tests)
- `apps/api/tests/test_incidents_api.py` — modified (two pinned counts)

Read for contract verification (read-only): `apps/api/app/smoke/registry.py`,
`apps/api/app/smoke/probe.py`, `apps/api/app/repositories/detection.py`,
`apps/api/app/services/telemetry.py`, `apps/api/app/schemas/telemetry.py`,
`apps/api/app/models/{incident,telemetry,deployment}.py`,
`apps/api/app/schemas/enums.py`, `apps/api/migrations/versions/0001_initial_schema.py`,
`apps/api/tests/test_detection.py`, `apps/api/tests/test_lifecycle.py`,
`.loop/tasks/SMOKE-4.dispatch.md`, `.loop/tasks/SMOKE-4-AUDIT.result.md`,
`.loop/tasks/SMOKE-4.result.md` (worker self-report, not evidence).

## EVIDENCE

### Gates actually run by this reviewer

| Gate | Command | Result |
|---|---|---|
| Focused new tests | `docker compose --env-file .env -f infra/docker-compose.yml run --rm api python -m pytest tests/test_smoke_detection.py -q` | **15 passed** |
| Affected suites | `… run --rm api python -m pytest tests/test_detection.py tests/test_incidents_api.py tests/test_lifecycle.py tests/test_new_rules.py tests/test_smoke_detection.py tests/test_scenario_db_pool_exhaustion.py tests/test_constraints.py -q` | **60 passed** |
| Image rebuild | `docker compose --env-file .env -f infra/docker-compose.yml build api` | success (image contains the Step 4 code) |
| Diff hygiene | `git diff --check` | clean (exit 0) |
| Adversarial probes (5 probe files, mounted read-only into `/app/tests/`, run against the disposable compose DB) | see below | results as tabulated |

### Worker evidence relied upon (self-report; not re-run by this reviewer)

Full backend suite `243 passed, 1 skipped`; eval contract `16 passed`.

### Reviewer probe results (verbatim, condensed)

**Trust boundary — check label / unit / value validation**

| Probe | Result |
|---|---|
| A: check label `attacker-check`, **not declared in the registry** (registry declares only `api-health`) | `triggered=True action=created incidents=1`, reason `… : attacker-check` — **incident created, evidence attached** |
| B: `check` label **missing entirely** (labels `{"reason": "timeout"}`) | `triggered=True action=created incidents=1`, reason `… : unknown` — **incident created** |
| D: `unit="count"` instead of `boolean`, label `api-health` | `triggered=True action=created incidents=1` — **incident created** |
| E: `value=7.0` (non-boolean) | `triggered=False action=not_triggered` |
| F: `value=0.5` (fractional) | `triggered=False` |
| R1: **plain metric ingest** (the ordinary `POST /telemetry/metrics` path, no probing) posts `smoke_check_failed`/`value=1` for registry service `kicauai/prod` with label `check="totally-made-up"` | `ingest accepted: 2 rejected: 0` → `rule: True created | incidents: [('smoke_check_failed', 'error', 'Smoke check failed')]` — **any ingest client fabricates a real ERROR-severity incident for a registry service** |
| R2: same via ingest with `unit="count"` and **no `check` label** | `ingest accepted: 2` → `rule: True created | incidents: [('smoke_check_failed', 'error')]` |

**Streak order / pass semantics**

| Probe | Result |
|---|---|
| `[1,0,1]` at threshold 2 (pass in the middle) | `triggered=False` — correct (the tail `[0,1]` contains a pass) |
| `[1,1,0]` at threshold 2 (pass in the tail) | `triggered=False` — correct |
| `[1]` (fewer than N) | `triggered=False action=insufficient_sample` — correct |
| `[0,1,1]` at threshold 2 | `triggered=True action=created` — correct |
| `[1,0,1]` explicit re-check | `triggered=False not_triggered` — confirmed twice |
| Standard tier, 3 failures 300 s apart (600 s span, window 300 s) | `triggered=True` — the lookback `interval × N` works |

**Multiple checks / evidence scope**

| Probe | Result |
|---|---|
| J: two checks, one real streak + one lone failure | reason names only `api-health`; evidence = **2 points (the real tail)**; the lone `api-page` failure and the 3 older `api-health` failures are **not** attached |
| S: `api-page` has a single failure **inside** the evidence window but no streak | reason names only `api-health`, but evidence **also** contains the `api-page` point (`smoke check 'api-page' failed at 12:04:00Z`) — unrelated failure attached |
| T: unknown label `made-up` (not in registry) | reason `… : api-health, made-up` — **an undeclared check appears in the incident reason**, and its 2 points are attached as evidence |

**Duplicates / occurrence count**

| Probe | Result |
|---|---|
| L: identical second detection run | `occurrences=1 evidence=2` — no duplicate incident, no duplicate evidence |
| L: new failing point added | `occurrences=2 evidence=3` — occurrence moves only for new points |

**Auto-resolve**

| Probe | Result |
|---|---|
| M: incident open, one fresh pass on the failing check (+ sibling passes) | eval `not_triggered` → 1st clear leaves the incident `open`, 2nd clear → `resolved`, action `auto_resolved` — correct |
| O2: failing check **silent**, sibling check passes | eval `triggered=True action=updated`, `occurrences=2 status=open` — the incident stays open while stale points remain in the lookback |
| P2/P3: failing check silent, sibling reports passes | `P2 eval: True updated` → `P3 eval: True unchanged` → incident **never** auto-resolves while the old failing points remain inside the lookback |
| Q: failing check's points **age out of the window** (later window), sibling reports passes | `Q2 eval: False not_triggered` → `Q3 eval: False auto_resolved` → incident **auto-resolved** although the failing check never reported a pass |

**Deployment attachment**

| Probe | Result |
|---|---|
| K: deployments at `streak-100 s` ("near"), `streak+60 s` ("after"), `streak-3600 s` ("toold") | exactly **one** evidence row, version `near` (the one before the streak), reason `last deployment before 2.2m before the failed check (correlation, not causal proof)` — no post-failure deployment attached; the `toold` one is outside the 1800 s deploy-regression lookback |

**Severity / rule count / registry**

| Probe | Result |
|---|---|
| severity per tier | critical → `Severity.ERROR`, standard → `Severity.WARNING`; both are legal `Severity` members and legal DB `incident_severity` CHECK values (`0001_initial_schema.py:164-165`) |
| `evaluated_rules` | `5`; distinct rules in one response: `['db_pool_exhaustion', 'deploy_regression', 'error_rate_spike', 'latency_spike', 'smoke_check_failed']` — the two pinned `== 4` assertions in `test_incidents_api.py` were updated to `5` in the same change |
| registry loaded once | `detection.py:817-820` — `_smoke_registry(settings)` is called once per `run_detection`, not per service |
| malformed registry | `detection.py:524-538` catches broadly, logs a warning, returns `None`; the smoke evaluation then reports insufficient sample and the other four rules keep working (worker test + probe D-run confirmed the other rule still evaluates) |
| detection stays DB-only | `detection.py` imports `httpx`/`requests` nowhere; `test_detection_does_not_use_an_http_client` passes; the only new I/O is the registry YAML read, which is a local file, not a network call |

## ISSUES

### ISSUE 1 — CRITICAL — unvalidated telemetry fabricates a real smoke incident for a registry service

**Files/lines**

- `apps/api/app/services/detection.py:620-633` — the evaluator groups points by
  `str(point.labels.get("check", "unknown"))` and never compares that label with the
  registry entry's declared checks (`entry.checks` is fetched at `:572` and used only
  for the tier). A missing label silently becomes the literal group `"unknown"`.
- `apps/api/app/services/detection.py:632` — the streak test is `all(point.value == 1
  for point in tail)`, i.e. only the *value* is inspected; `unit` is never checked
  against the `boolean` unit the runner emits (`apps/api/app/smoke/probe.py:49,53,292-296`).
- `apps/api/app/services/correlation.py:162-184` — the same unvalidated label is used
  to build the evidence reason (`smoke check '<label>' failed …`).

**Reproduction (disposable compose DB, plain ingest, no probing, no pilot URL)**

```
R1 ingest accepted: 2 rejected: 0
R1 rule: True created | incidents: [('smoke_check_failed', 'error', 'Smoke check failed')]
R2 ingest accepted: 2
R2 rule: True created | incidents: [('smoke_check_failed', 'error')]
```

Two `POST /api/v1/telemetry/metrics` points — `metric_name=smoke_check_failed`,
`value=1`, `labels={"check": "totally-made-up"}`, for the registry service
`kicauai/prod` — produce a genuine **ERROR-severity** incident titled "Smoke check
failed", with evidence rows and a Telegram alert, although nothing was ever probed.
The `unit="count"` variant (R2) and the missing-`check`-label variant (probe B) behave
identically. Probe A shows the same for a label that the registry does not declare.

**Why this is a defect, not a contract nuance**

- The registry is the only declaration of what is probed
  (`apps/api/app/smoke/registry.py:1-13`, `config/services.yaml` header). A check label
  absent from `entry.checks` cannot have been produced by a probe of that service.
- The metric namespace is not a secret and the ingest endpoint is open to every producer
  that holds the shared `INGEST_API_KEY`; the smoke runner is simply the only *legitimate*
  writer. Nothing in the pipeline distinguishes the two.
- Consequence: a false incident (ERROR severity, correct-looking title, attached
  evidence, Telegram alert, and downstream `investigation_auto_trigger` in production)
  for a service that is healthy — plus, per probe T, an incident *reason* that names a
  check that does not exist, which sends the operator (and the LLM) looking for a probe
  that was never configured.

**Severity**: CRITICAL. Any holder of the ingest key can manufacture incidents for the
pilot services.

**Direction of a fix** (not applied here): restrict the evaluator to the checks the
registry declares for that service (`{c.name for c in entry.checks}`), ignore points
whose `check` label is missing or undeclared, and require `point.unit == "boolean"`
(and `value in (0, 1)`) before a point may count as an observation. The same
restriction belongs in `correlation.py`'s smoke branch so evidence cannot name an
undeclared check.

### ISSUE 2 — HIGH — the incident reason and the evidence set can contain a check that is not failing / not declared

**Files/lines**: `apps/api/app/services/detection.py:669-679` (reason lists every
group whose tail is all-failures, including groups whose label is not in the registry —
probe T: `… : api-health, made-up`);
`apps/api/app/services/correlation.py:162-184` attaches **every** failing point in the
evidence window, regardless of whether its check is currently failing — probe S attached
the unrelated `api-page` failure.

Probe J shows the intended behaviour is otherwise correct (only the real tail attached,
reason names only the failing check). The gap is that "currently failing" is computed
per *label group*, and the label set is not constrained to the registry, plus the
evidence query is not constrained to the failing checks. Fixing ISSUE 1 removes the
"undeclared check" half; restricting the evidence query to the failing checks (the same
set the reason names) removes the "unrelated failure" half.

**Severity**: HIGH (operator-facing false statement on the incident and in the LLM
prompt; a misleading evidence set on a real incident).

### ISSUE 3 — MEDIUM — an incident can auto-resolve while the check that failed never reported a pass

**Files/lines**: `apps/api/app/services/detection.py:625-667` — `judged` is a
**service-level** flag (`if len(ordered) >= threshold: judged = True`) computed over all
check groups, and the not-triggered verdict (`sufficient_sample=True`) is returned as
soon as *no* group has a failing tail, regardless of which group raised the incident.

**Reproduction (probe Q)** — a service with two registry checks:

1. `api-health` fails twice → incident created (open).
2. `api-health` stops reporting entirely (runner stopped probing it); the sibling
   `api-page` reports three healthy passes.
3. `Q2 eval: False not_triggered` → `Q3 eval: False auto_resolved` → incident
   **resolved**, although `api-health` never reported a pass.

The mirror case (probe P) shows the opposite bias: while the old failing points are
still inside the lookback, the incident never clears (`P3 eval: True unchanged`), so
the behaviour depends on an accident of the query window rather than on the check's
actual state. Probe M (the same check does report a pass) is correct.

The one-incident-per-service contract is not the problem — the fingerprint is
service-scoped by design — the problem is that the "clear" verdict is service-scoped
while the incident is caused by a specific check, so a sibling check's data can clear
another check's incident. The dispatch asked for exactly this multi-check partial-data
case to be examined.

**Severity**: MEDIUM. An open smoke incident can be closed by a different check's
healthy data.

**Direction of a fix** (not applied here): carry the failing check set on the
evaluation (or re-derive it from the incident's stored reason/rule state) and only
treat the run as "clear" when the checks that were failing have themselves reported
non-failing observations — a sibling check's passes must not count as a clear for a
check that is silent.

### ISSUE 4 — LOW — the lookback is the *minimum* of the window and the tier span, so an old window can keep a stale streak alive

**Files/lines**: `apps/api/app/services/detection.py:594-604` —
`earliest = min(start, end - timedelta(seconds=lookback))` widens the query to the
*earlier* of the request window start and the tier lookback, and the query is bounded
only by `end`.

Probe I: with a 5-hour request window, two failures 5 h old trigger a fresh incident
(`I stale-5h-wide-window: True created incidents= 1`). The tail is "the last N points
inside the window", so a wide window makes arbitrarily old points the current streak.
The tier-relative bound (`interval × N`) exists precisely to keep the verdict tied to
the tier's cadence; `min()` lets an operator-supplied window override it in the
"stale" direction. Note the same construction is what makes the standard-tier
900 s streak work (probe J), so the fix must keep that behaviour — e.g. bound the
query by `end - lookback` **and** the window start, i.e. use the later of the two
bounds for the *tail* while still allowing the streak to start before the window.

**Severity**: LOW (the default scheduler window is 300 s and the default scheduler
posts `window_seconds=300`, so the shipped path is unaffected; a manual wide-window
detection call can manufacture a stale incident).

### ISSUE 5 — INFO — the occurrence counter also moves on non-failure observations

`apps/api/app/services/detection.py:635` sets `latest = max(point.recorded_at for point
in points)` over **all** points, including passes. `_persist_incident`
(`detection.py:612-618`) then bumps `occurrence_count` whenever `latest_at >
last_detected_at`, so a fresh **pass** point increments the occurrence counter of a
still-open incident (probe O2: `occurrences: 2` after only sibling passes arrived).
The model comment (`apps/api/app/models/incident.py:85-87`) describes the counter as
"how many times a newer **anomalous** event was observed". Note this mirrors the
pre-existing pattern of the other rules (`latest` over all points in
`_evaluate_error_rate`, `detection.py:173`), so it is a pre-existing convention rather
than a Step 4 regression — listed for completeness, not as a blocker.

## COVERAGE LIMITS

- **The reviewer's own full-backend rerun was cut short** by the instruction to write
  the artifact at once. The reviewer did run, independently: the focused new file
  (15 passed), the six affected detection/lifecycle/incidents/constraint files (60
  passed), an image rebuild, and `git diff --check` (clean). The **full** backend suite
  (`243 passed, 1 skipped`) and the eval contract suite (`16 passed`) are the worker's
  self-report and were **not** re-run by the reviewer. This is a coverage limit of the
  review, not a product defect.
- **The adversarial probes were executed against the repo's disposable compose test
  database** (`migrated_database` + `clean_tables` fixtures, which drop and recreate
  `public` and truncate all domain tables). No shared/prod DB was touched; the probe
  files were mounted read-only into `/app/tests/` from `/tmp` and never written into the
  repository tree (`git status` shows no probe file; the one temporary copy was removed
  immediately).
- **No live pilot HTTP**: `config/services.yaml` targets (`office.naviku.com`,
  `kicauai.com`, `contentflow.naviku.com`) were never contacted. All probe results
  come from synthetic metric rows and `httpx` stubs.
- **Production Telegram/webhook delivery was not exercised** — the alert path was
  verified by its call site and by the incident rows it creates, not by a delivered
  message. Alerting env vars were blanked during the probe runs so no outbound call was
  attempted.
- **The web/OpenAPI/contract layers were not re-reviewed** for this diff; the rule
  adds no new API field (`rule_id` is already a free-form string in
  `apps/api/app/schemas/incidents.py:26` and in
  `packages/contracts/openapi/openapi.json`), so no contract change was expected — that
  was checked by grep only, not by a contract-regeneration diff.
- **`.env.example` was not updated** with the two new severity settings
  (`DETECTION_SMOKE_CRITICAL_SEVERITY`, `DETECTION_SMOKE_STANDARD_SEVERITY`); they are
  configurable via `Settings` and legal `Severity` values, but undocumented in the
  example env file. `docs/api.md` still describes "dua rule" (two rules) and an
  `evaluated_rules: 2` sample. Both are documentation drift outside the owned file
  list of this step.
- **Concurrency** (two detection runs at once) and **the detection rule's behaviour
  under `investigation_auto_trigger=true`** were not exercised.
- **Pre-existing unrelated working-tree changes** were ignored per scope:
  `.loop/state.md`, `eval/results/latest.json`, `eval/tests/test_log_forwarder.py`,
  `packages/investigator-client-py/`, `packages/investigator-client-ts/`,
  `scripts/alert_collector.py`, `scripts/log_forwarder.py`.

## Summary

The rule's mechanics are largely right and were confirmed empirically: the streak is the
last N observations per check, a pass in the middle or in the tail breaks it, fewer
than N observations is insufficient sample, the tier lookback (`interval × N`) makes a
900 s standard-tier streak reachable through a 300 s window, one service yields one
incident with one fingerprint, the reason lists the failing checks, the failing tails
are attached as evidence, the latest pre-streak deployment is attached exactly once with
a clear non-causal reason, a repeated run neither duplicates the incident nor the
evidence, the occurrence counter moves only for new points, severity follows the tier
with legal enum values, `evaluated_rules` is exactly 5 with the two pinned assertions
updated in the same change, the registry is loaded once per run, a broken registry does
not break the other four rules, and detection stays free of network calls.

Three defects block acceptance:

1. **CRITICAL** — the rule trusts raw telemetry: a check label that the registry does
   not declare, a missing label, or a wrong unit all produce a genuine ERROR-severity
   incident for a registry service, and the **ordinary metric-ingest endpoint** is enough
   to do it (probes A, B, D, R1, R2). The registry is the only declaration of what is
   probed; the evaluator must restrict observations to the declared checks and to the
   `boolean` unit.
2. **HIGH** — the incident reason and the evidence set can name or attach a check that
   is not failing and not declared (probes S, T).
3. **MEDIUM** — with multiple checks, an open incident can auto-resolve although the
   check that failed never reported a pass, because the clear verdict is
   service-scoped while the incident is caused by one check (probe Q; mirror case in
   probe P).

Two lower findings (lookback bound vs. wide window, occurrence counter on passes) are
documented but not blocking.
