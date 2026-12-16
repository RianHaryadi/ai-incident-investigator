STATUS: done

# SMOKE-4-AUDIT — implementation map for `smoke_check_failed` detection

Read-only audit. No source, test, config, git state, DB, or network change was made.
Only this file was written.

## SKILLS LOADED

| Skill | Source | Status |
|---|---|---|
| `test-driven-development` | Hermes Brain MCP `hermes_skill_get` → `software-development/test-driven-development/SKILL.md` | loaded (full body read) |
| `database-backed-feature-development` | Hermes Brain MCP `hermes_skill_get` → `software-development/database-backed-feature-development/SKILL.md` | loaded (payload exceeded inline token limit; saved to tool-result file and read from there — header + Procedure/Implementation/TAHAP-3 sections read) |

Both MCP calls succeeded (`success: true`). No skill was unavailable, so no fallback
procedure was needed.

Skill constraints that bind the implementation:
- TDD: one focused failing test per behavior, watch it fail for the *right* reason, then
  minimal implementation (`test-driven-development`, "Iron Law").
- "Pinned registry counts rot on expansion": adding a rule invalidates every count
  assertion pinned to the old size — grep and update in the same change.
- One writer per file; the SMOKE-3 worker owns `apps/api/app/smoke/probe.py`,
  `scripts/run_smoke.py`, `scripts/run_scheduler.py`, compose files. This audit's
  implementation slice touches **different** files (see IMPLEMENTATION MAP).
- Keep transaction ownership at the orchestration boundary; read back persisted state.

## IMPLEMENTATION MAP

### 1. Rule constant, title, evaluator, evaluation tuple, aggregation

| What | File:line (current) | Required change |
|---|---|---|
| Rule constants | `apps/api/app/services/detection.py:44-47` | add `RULE_SMOKE_CHECK_FAILED = "smoke_check_failed"` |
| Titles | `apps/api/app/services/detection.py:49-54` | add `RULE_SMOKE_CHECK_FAILED: "Smoke check failed"` — the title is looked up **statically** at `detection.py:583` (`title=RULE_TITLES[evaluation.rule_id]`) and again in the alert queue at `detection.py:730-732` (`RULE_TITLES.get(...)`). A per-check title ("api-health failed") is **not** reachable without changing that lookup (see RISKS R4). |
| Evaluator | new function after `detection.py:512` (end of `_evaluate_deploy_regression`), signature mirroring the others (`session, *, service, start, end, window_seconds, settings`) | `_evaluate_smoke_check(...) -> RuleEvaluation` |
| Evaluation tuple | `detection.py:661-694` (the 4-tuple passed to the `for evaluation in evaluations` loop at `:695`) | append the 5th evaluator. **One evaluation per service, not per check** — the fingerprint is service-scoped (see §4). |
| `evaluated_rules` counter | `detection.py:786` (`evaluated_rules=len(RULE_TITLES)`) | becomes `5` automatically once the title is added — **no code change**, but see TEST MAP for the pinned assertions. |
| Correlation rule constants | `apps/api/app/services/correlation.py:20-23` | add the same constant (this module keeps its own copy of the rule ids) |
| Correlation metric candidates | `correlation.py:91-194` (`_metric_candidates`) | **must add a `RULE_SMOKE_CHECK_FAILED` branch.** Today any unknown `rule_id` falls through to the db_pool default branch (`correlation.py:161-194`) — an unpatched smoke rule would silently attach `db_pool_used`/`db_pool_max` evidence instead of smoke evidence. |
| Correlation deployment attachment | `correlation.py:291-319` (block inside `correlate_evidence`), reason text at `correlation.py:210-215` | rule-specific lookback + reason (see §5) |
| Investigation summary metrics | `apps/api/app/services/investigation.py:255-260` (`metric_names` tuple in `_summary_metrics`) | optional: add `"smoke_check_failed"` so the backend-computed summary (not the model) sees smoke failures. Any new metric name needs a counting branch in the same function (`investigation.py:268-290`). |
| Investigation evidence ranking | `apps/api/app/services/investigation.py:141-160` (`_relevance_score`) | optional: metric reasons are scored 3 only when they contain `ratio`/`5xx`/`latency`/`slowest`; a smoke reason like `smoke check 'api-health' failed (timeout)` scores 2. Add a keyword (e.g. `smoke`/`failed`) if smoke evidence must rank with the strong ones. |
| Mock provider cause map | `apps/api/app/providers/llm/mock.py:51-59` (`_cause_for_rule`) | optional: unknown rule id → `"unclassified_service_degradation"`. A `smoke_check_failed` branch gives the mock a meaningful cause. Not needed for detection correctness. |

### 2. Tier from the registry — no duplicate config

Contract already landed in `a4c2e48`; use it as-is:

- Registry file: `config/services.yaml` (3 pilot services). Path setting:
  `apps/api/app/core/config.py:245` `smoke_registry_path: str = "config/services.yaml"`.
  The file is shipped in the API image (`infra/docker/api.Dockerfile`, `COPY config ./config`),
  and the container `WORKDIR` is `/app`, so `/app/config/services.yaml` resolves.
- Loader: `apps/api/app/smoke/registry.py:165-175` (`load_registry`), lookup
  `registry.py:139-143` (`find(name, environment)`), tier enum `registry.py:38-42`
  (`ServiceTier.CRITICAL` / `STANDARD`).
- **Threshold and interval come from Settings, never from YAML** (registry docstring
  `registry.py:11-12`; helpers `registry.py:189-202`):
  `tier_failure_threshold(tier, settings)` → `smoke_critical_failure_threshold=2` /
  `smoke_standard_failure_threshold=3` (`config.py:246-249`);
  `tier_interval_seconds(tier, settings)` → 60 s / 300 s (`config.py:246,248`).
- Do **not** add a second tier/interval/threshold config. The evaluator computes
  `N = tier_failure_threshold(tier, settings)` per service.

Joining service → tier: the detection loop iterates DB `Service` rows
(`detection.py:649-653` → `repository.list_services`), while the registry is keyed by
`(name, environment)`. The smoke runner ingests with exactly the registry's
`name`/`environment` (`apps/api/app/smoke/probe.py:57-59`, `:266-297`), and ingest
creates the `Service` row via `get_or_create`
(`apps/api/app/services/telemetry.py:161-189` → `app/repositories/services.py:16-56`),
so `registry.find(service.name, service.environment)` matches.

**Behavior when the service is absent from YAML** (e.g. `checkout-api/demo` in the
existing tests): `registry.find` returns `None` → no tier → no threshold → the rule
must **not** trigger and must report `sufficient_sample=False`
(`RuleEvaluation` fields `detection.py:65-75`). Reason string e.g.
`"service not in smoke registry"`. Emitting `sufficient_sample=False` (not
`not_triggered`) is deliberate: `run_detection` only calls `_maybe_auto_resolve` when
`evaluation.sufficient_sample` is true (`detection.py:698-714`), so a registry-less
service can never clear a smoke incident.

Load the registry **once per `run_detection` call**, not per service. Failure handling:
`load_registry` raises `SmokeRegistryError` when the file is missing/malformed
(`registry.py:165-175`, `:146-162`). Detection must degrade gracefully (log a warning,
skip the smoke rule, keep the other four rules running) rather than fail the whole
detection run. Cache by `(path, mtime)` if the file is re-read per run.

### 3. Exact point-order / streak algorithm

Data source: `MetricPoint` rows (`apps/api/app/models/telemetry.py:59-83`) with
`metric_name = "smoke_check_failed"` (`apps/api/app/smoke/probe.py:49`), unit
`"boolean"`, `value = 1` for fail / `0` for pass (`probe.py:276-281`), labels
`{"check": <name>, "status_code", "duration_ms", "reason"}` (`probe.py:71-79`).

Note the counter-intuitive shape: the metric name says "failed" but a **pass is
recorded as value 0 in the same metric**. A "success breaks the streak" is therefore a
row with `value == 0`.

Query: `repository.metric_points(session, service_id=..., metric_names=("smoke_check_failed",), start=..., end=...)`
(`apps/api/app/repositories/detection.py:43-61`) already returns rows ordered by
`(recorded_at, id)` — deterministic. No new repository function is strictly required;
grouping by `labels["check"]` in the service layer is enough (labels is a JSONB dict on
the ORM object).

Algorithm per service:

```
N       = tier_failure_threshold(tier, settings)         # 2 critical, 3 standard
lookback= tier_interval_seconds(tier, settings) * N      # 120 s / 900 s
points  = metric_points(service, ("smoke_check_failed",), end - lookback, end)
group   = points grouped by labels["check"]               # per (service, check)
for each check:
    ordered = group[check] sorted by (recorded_at, id)    # ascending
    tail    = ordered[-N:]
    failing = len(tail) == N and all(p.value == 1 for p in tail)
```

`failing` means: the **last N results of that check are all failures**. A success
(`value == 0`) inside the tail breaks the streak (it is not in the tail, or it is and
the check is therefore not failing). If a check has fewer than N observations in the
lookback it is simply not failing (no verdict) — it must not block another check from
failing.

Why the lookback must exceed the request window: the request window default is
`detection_window_seconds = 300` (`config.py:184`) and the scheduler posts
`SCHEDULER_WINDOW_SECONDS=300` (`scripts/run_scheduler.py:15`,
`infra/docker-compose.yml:96`). The standard tier probes every 300 s and needs 3
consecutive failures → a 900 s span. Inside a 300 s window the standard tier can never
reach N=3. Precedent for a rule-owned lookback that ignores the request window:
`_evaluate_deploy_regression` (`detection.py:423-443`) uses
`settings.detection_deploy_regression_window_seconds` (1800 s) instead of the request
window. Apply the same pattern: the smoke evaluator computes its own lookback from
tier interval × threshold. No new setting is required; if one is preferred, add
`detection_smoke_lookback_seconds` to `config.py` — but the tier-derived value is
already exact.

Ordering caveat (real, not theoretical): `probe._iso_now()` stamps with millisecond
precision (`probe.py:82-87`), so two different checks probed in the same cycle can
share a `recorded_at`; the tie is broken by `MetricPoint.id` = UUID4 (random), i.e. the
order of same-cycle rows is not stable across runs. Per-check ordering is unaffected
(one point per check per cycle, timestamps differ across cycles), so the streak
algorithm stays deterministic. Do not rely on cross-check ordering.

Also record for the evaluation:
- `started_at` = `recorded_at` of the **oldest** point of the failing tail (the start
  of the streak) — this is what "the check failed since X" means and what the incident
  `started_at` must be (`detection.py:580`).
- `peak_at` = `recorded_at` of the newest failing point.
- `latest_at` = `recorded_at` of the newest observation (any value) for the service.
- `reason` = e.g. `smoke check 'api-health' failed 3 consecutive times (threshold 3, tier standard, last failure 2026-12-02T10:00:00Z)` — must name the failing checks.

### 4. Several failed checks → one incident, one fingerprint, all check evidence

Fingerprint: `incident_fingerprint(service_id, environment, rule_id)`
(`detection.py:93-99`) = sha256 of `"{service_id}:{environment}:{rule_id}"`. It contains
**no check name**. Therefore:

- With `rule_id = "smoke_check_failed"` (one constant for all checks) all failing
  checks of one service share one fingerprint → **one active incident per
  (service, environment)**, exactly as the spec requires.
- Dedup is enforced by the DB, not only by code: partial unique index
  `uq_incidents_active_fingerprint` on `fingerprint` where status not in
  (resolved, closed) (`apps/api/app/models/incident.py:38-47`,
  `apps/api/migrations/versions/0002_detection_incident_fields.py:63-68`), plus the
  `IntegrityError` fallback in `_persist_incident` (`detection.py:592-602`).
- `rule_id` column is `String(100)` (`models/incident.py:87-89`) — `"smoke_check_failed"`
  (17 chars) fits; no migration needed.

All check evidence appears because evidence rows are per **metric point**, not per
check: `correlate_evidence` inserts one `IncidentEvidence` row per candidate metric
point (`correlation.py:251-261` → `repository.add_metric_evidence`,
`repositories/detection.py:275-287`), and the unique index is on
`(incident_id, metric_point_id)` (`models/incident.py:125-131`). Different checks
contribute different metric points → different evidence rows → all appear on the one
incident. Evidence count per incident is capped by
`detection_evidence_metric_limit = 30` (`config.py:219`).

Consequence for the correlation branch (§1): the smoke branch must return the
**failing** smoke metric points (value == 1) as candidates with a reason that names
the check, e.g.
`"smoke check 'api-health' failed at 10:00:00Z (reason=timeout)"`.
The candidate window for the rule must cover the streak, which may start **before**
the request window: use `incident.started_at` (oldest failing point) as the lower
bound and `window_end` as the upper bound, not `window_start`.

### 5. Deployment attachment — "last deploy before the check failed"

Existing generic path (`correlation.py:291-319`): lower bound
`incident.started_at - detection_deployment_window_seconds` (**600 s**,
`config.py:217`), upper bound `incident.started_at`, limit
`detection_evidence_deployment_limit` (5), reason from `_deployment_reason`
(`correlation.py:210-215`): `"deployment {version} {delta} before incident
(correlation, not causal proof)"`.

The spec asks for the **deploy-regression lookback** (`1800 s`,
`detection_deploy_regression_window_seconds`, `config.py:201`) and a reason equivalent
to "deploy terakhir sebelum check gagal". Implement as a rule-specific branch inside
`correlate_evidence` (it already receives `rule_id`, `correlation.py:223`):

- lower bound = `incident.started_at - settings.detection_deploy_regression_window_seconds`
- upper bound = `incident.started_at` (the streak start = the moment the check started
  failing), so the chosen deployment is genuinely the last one *before* the failure
- limit 1 (the *last* deployment) — reuse `repository.deployments_before`
  (`repositories/detection.py:111-131`), which already orders `deployed_at DESC`
- `relevance_reason` (English, matching repo style; the repo has no Indonesian strings
  in evidence reasons today): `"last deployment {version} before the failed check
  (correlation, not causal proof)"` — keep the "(correlation, not causal proof)"
  suffix, it is the repo's contract for deployment evidence
  (`correlation.py:1-6`, `:210-215`).

Why not reuse the generic 600 s block unchanged: 600 s is shorter than the required
1800 s lookback, and the generic reason text does not say "before the check failed".

Deployment rows for smoke services exist: the runner posts a deployment on version
change (SMOKE-3 contract), landing in `DeploymentEvent`
(`models/deployment.py`), ingested via `POST /api/v1/deployments`
(`apps/api/app/api/v1/endpoints/deployments.py`).

### 6. Severity mapping — vocabulary mismatch (must be reported, not guessed)

Existing enum (`apps/api/app/schemas/enums.py:10-15`):

```
Severity.DEBUG = "debug" | INFO = "info" | WARNING = "warning" | ERROR = "error" | CRITICAL = "critical"
```

The spec's vocabulary ("critical tier = high", "standard = medium") **does not exist**
in the code:

- No `high`, no `medium` in `Severity`.
- The DB CHECK constraint on `incidents.severity` allows only
  `debug, info, warning, error, critical` (`apps/api/migrations/versions/0001_initial_schema.py:164-165`),
  so `"high"`/`"medium"` **cannot be stored** — a literal implementation would fail at
  the DB constraint.
- The tier vocabulary is a different axis: `ServiceTier.CRITICAL` / `ServiceTier.STANDARD`
  (`registry.py:38-42`) selects the *interval* and the *failure threshold*, not a severity.

Proposed mapping onto the real enum (needs user confirmation):

| Tier | Spec word | Repo enum (proposed) | Rationale |
|---|---|---|---|
| `ServiceTier.CRITICAL` | high | `Severity.ERROR` | one step below `CRITICAL`, which is reserved for measured error-rate/pool exhaustion (`config.py:189,195`); a smoke failure is a probe failure, not a confirmed outage |
| `ServiceTier.STANDARD` | medium | `Severity.WARNING` | matches `detection_latency_severity = WARNING` (`config.py:199`) |

Alternative if the user wants the literal "high" feel: critical tier → `Severity.CRITICAL`,
standard tier → `Severity.ERROR`. Both are legal in the DB; the choice changes alerting
urgency, so it is a product decision, not a mechanical one.

Where the severity lives: unlike the other four rules (severity is a per-rule constant
in Settings, e.g. `config.py:189,195,199,205`), the smoke severity is **per service
tier**. Options:
- (a) two new Settings fields (`detection_smoke_critical_severity`,
  `detection_smoke_standard_severity`) — matches the repo convention "every threshold
  lives in Settings so rules never hardcode numbers" (`config.py:183`); **recommended**;
- (b) a hardcoded tier→severity map in `detection.py` — violates that convention.
- The evaluator sets `RuleEvaluation.severity` per service; `_persist_incident` merges
  severity upward with `_max_severity` (`detection.py:106-107`, `:608-611`), so a
  stable tier keeps the incident severity stable.

### 7. Auto-resolve path proof for this rule

`_maybe_auto_resolve` (`detection.py:515-560`) is rule-agnostic:

- fingerprint = `incident_fingerprint(service.id, service.environment, evaluation.rule_id)`
  (`detection.py:530-532`) → identical to the fingerprint used at creation
  (`detection.py:572-574`) → it finds the incident this rule created. ✔
- lookup: `repository.active_incident_for_update` — selects the incident whose status
  is not resolved/closed, `FOR UPDATE` (`repositories/detection.py:134-147`). ✔
- counter: `incident.consecutive_clear_count` (`models/incident.py:82-84`), incremented
  per clear run, reset to 0 when the rule fires again (`detection.py:605-607`). ✔
- threshold `settings.detection_auto_resolve_clears` (3, `config.py:209`); `0`
  disables (`detection.py:527-529`). ✔
- on resolve: status/resolved_at/resolved_by/note set (`detection.py:539-548`) and a
  `resolved` alert queued (`detection.py:549-559`, dispatched at `:764-780`). ✔
- call site: `detection.py:698-714` — auto-resolve is attempted **only** when
  `not evaluation.triggered and evaluation.sufficient_sample`. ✔

Therefore the smoke rule auto-resolves **iff the evaluator returns
`triggered=False, sufficient_sample=True`** when the service is healthy. Contract for
the evaluator:

- healthy (last N results of every check are successes, or the previously failing
  check recovered) → `triggered=False, sufficient_sample=True` → clear run counted.
- no data / not enough observations → `sufficient_sample=False` → **no** clear counted
  (a silent runner must not auto-resolve an incident).
- service not in the registry → `sufficient_sample=False` (same reason).

Existing proof in the suite for the generic path:
`apps/api/tests/test_lifecycle.py:135-200` (`test_auto_resolve_after_clear_runs`,
monkeypatches `detection_module.get_settings` — note `get_settings` is imported into
the module namespace at `detection.py:29`, so patching the module attribute is the
supported test seam).

### 8. Test map (TDD) and exact commands

New test file: `apps/api/tests/test_smoke_detection.py` (tracked; the image does not
mount source, so the file must be in the image — `infra/docker/api.Dockerfile` dev
stage `COPY apps/api/tests ./tests`).

RED-first cases, one behavior each:

1. `test_smoke_check_failed_triggers_after_threshold` — critical tier, 2 consecutive
   `value=1` points for `check=api-health` → rule triggered, action `created`,
   `incident_id` set, incident `rule_id == "smoke_check_failed"`.
2. `test_smoke_check_not_triggered_below_threshold` — 1 failure (N=2) → not triggered.
3. `test_smoke_success_breaks_the_streak` — [fail, fail, success, fail] with N=2 →
   not triggered (the success sits between the failures).
4. `test_smoke_failures_in_separate_checks_create_one_incident` — two different checks
   failing → exactly **one** incident, and evidence rows for **both** checks are present
   (assert via `IncidentEvidence` joined to the metric points' `labels["check"]`).
5. `test_smoke_streak_spans_more_than_the_request_window` — points 600 s apart,
   request window 300 s → still triggered (proves the tier-derived lookback).
6. `test_smoke_service_absent_from_registry_is_not_evaluated` — service not in YAML →
   `triggered is False`, `sufficient_sample` false ⇒ action `insufficient_sample`, no
   incident row.
7. `test_smoke_severity_follows_tier` — critical tier → mapped severity;
   standard tier → mapped severity (pins the §6 mapping once the user confirms it).
8. `test_smoke_incident_links_last_deployment_before_failure` — a deployment 900 s
   before the streak start and one 3600 s before → only the 900 s one is linked, and
   `relevance_reason` contains "before the failed check".
9. `test_smoke_auto_resolves_after_clear_runs` — incident created, then healthy points
   → after `detection_auto_resolve_clears` clear runs the incident is resolved
   (mirror `test_lifecycle.py:135-200`).
10. `test_smoke_detection_has_no_llm_dependency` — reuse the existing guard style
    (`test_detection.py:647-660`): `app/services/detection.py` must not import httpx/
    requests/openai. Note `app.smoke.registry` imports only `yaml` + `pydantic`
    (no httpx) — but import `app.smoke.registry`, **not** `app.smoke` (the package
    `__init__` is httpx-free too, but `app.smoke.probe` imports httpx — keep detection
    off that module). `pyyaml` is already an API dependency
    (`apps/api/pyproject.toml`).

Registry seam for tests: `detection.py` reads `settings.smoke_registry_path`
(`config.py:245`). Point it at a tmp YAML via monkeypatch of `detection.get_settings`
(the same seam `test_lifecycle.py` uses) — the shipped `config/services.yaml`
(`hermes-office`, `kicauai`, `contentflow`, all `environment: prod`) can also be used
directly, but a tmp file keeps the test independent of the shipped registry.

Fixtures to reuse: `make_service` pattern (`test_detection.py:27-31`),
`MetricPoint` construction with `labels={"check": ...}`, `DeploymentEvent`
(`test_new_rules.py:39-52`), `DetectionRunRequest` with explicit from/to.

**Old pinned rule-count assertions that MUST be updated in the same change**
(skill: "Pinned registry counts rot on expansion"):

| File:line | Current | New |
|---|---|---|
| `apps/api/tests/test_incidents_api.py:211` | `assert first_body["evaluated_rules"] == 4` | `== 5` |
| `apps/api/tests/test_incidents_api.py:231` | `assert body["evaluated_rules"] == 4` | `== 5` |

Also checked and **not** affected: `evaluated_rules` appears only as an unconstrained
integer in `apps/api/app/schemas/detection.py:58`,
`packages/contracts/openapi/openapi.json:217-221`, and
`apps/web/src/types/api.ts:328` — no count is pinned there, so the OpenAPI contract
and the web client need **no** regeneration for this change. `docs/api.md:397` shows
`"evaluated_rules": 2` (already stale, two rules) — optional doc fix, outside the
detection slice.

Existing incident-count assertions that stay valid because the smoke rule cannot fire
for those fixtures: `test_detection.py:332` (`incidents_created == 2`, services
`checkout-api/demo` are not in the registry), `test_detection.py:589,610,632`,
`test_lifecycle.py:132,142` (`>= 1`), `test_scenario_db_pool_exhaustion.py:322`
(`len(db_pool_results) == 1`).

Exact focused commands (image does not mount source → rebuild first):

```bash
# 1. build the image so the new test file and code are inside it
docker compose --env-file .env -f infra/docker-compose.yml build api

# 2. RED/GREEN loop on the new file only
docker compose --env-file .env -f infra/docker-compose.yml run --rm api \
  pytest tests/test_smoke_detection.py -q
#    (or: make test-api-file FILE=tests/test_smoke_detection.py)

# 3. affected existing files (pinned evaluated_rules assertions live here)
docker compose --env-file .env -f infra/docker-compose.yml run --rm api \
  pytest tests/test_detection.py tests/test_incidents_api.py tests/test_lifecycle.py \
         tests/test_new_rules.py tests/test_smoke_registry.py -q

# 4. full backend regression before commit
make test-api            # docker compose run --rm api python -m pytest -q
make test-eval           # eval contract tests
```

Runner note: `scripts/run_detection.py` summarises `evaluated_rules` but pins no
value — no change needed.

## RISKS / ASSUMPTIONS

- **R1 (blocking decision) — severity vocabulary.** The spec's "high"/"medium" do not
  exist in `Severity` and are rejected by the DB CHECK constraint
  (`0001_initial_schema.py:164-165`). §6 proposes ERROR/WARNING and the alternative
  CRITICAL/ERROR. Needs user confirmation before it is written into Settings.
- **R2 — lookback vs request window.** Standard tier needs a 900 s streak; the default
  request/scheduler window is 300 s. A rule that only reads the request window can
  never fire for the standard tier. The tier-derived lookback (interval × N) is the
  proposed fix; if the operator instead expects the scheduler window to be widened,
  that is a different (and slower) change.
- **R3 — title cannot name the failing check** without changing the static
  `RULE_TITLES` lookup (`detection.py:583`, `:730-732`). The failing check names
  therefore live in the evaluation `reason` and in the evidence rows. If the incident
  title must list the checks, the title lookup must become evaluation-driven.
- **R4 — one incident per service** means the title and reason are the only place that
  distinguishes "one check failing" from "three checks failing"; the dashboard shows
  `incident.rule_id` as a badge (`apps/web/src/features/incidents/IncidentDetailPage.tsx:382`)
  and would show the same badge for both.
- **R5 — correlation fall-through.** If the `RULE_SMOKE_CHECK_FAILED` branch in
  `correlation.py:_metric_candidates` is missing, the rule silently attaches
  db_pool gauges as evidence (`correlation.py:161-194`). Must be in the same change.
- **R6 — no data is not healthy.** A stopped runner yields no observations → the rule
  reports `sufficient_sample=False` → the incident never auto-resolves and is never
  falsely cleared. The runner-stopped case is covered separately by the heartbeat
  alerting (SMOKE-3), not by this rule.
- **R7 — stale last failure.** If the runner dies right after a failing streak, the
  tail still contains N failures inside the lookback and the rule keeps triggering
  (or re-creates after a resolve). Tightening this needs a freshness bound
  (e.g. the newest observation must be younger than 2 × interval) — a behaviour
  decision, not yet specified.
- **R8 — multi-check semantics on clear.** With one evaluation per service, a service
  whose check A recovered while check B stopped reporting can be judged "clear" and
  auto-resolve the shared incident, even though check B is unobserved. Documented
  consequence of the one-incident-per-service design; tightening it means per-check
  evaluations and therefore a per-check fingerprint, which contradicts the spec.
- **R9 — registry is a file on the API's disk.** The API image ships `config/`
  (`infra/docker/api.Dockerfile`), so `config/services.yaml` resolves inside the
  container (`WORKDIR /app`). Outside the container the path is CWD-relative
  (`config.py:166-167` comment on relative paths) — running the API from another
  directory makes the registry unreadable; the evaluator must degrade to "no smoke
  rule" instead of raising.
- **R10 — same-millisecond ties.** `probe._iso_now()` uses millisecond precision
  (`probe.py:82-87`), so same-cycle points can share `recorded_at` and are ordered by
  random UUID4 (`repositories/detection.py:59`). Per-check streak order is unaffected
  (one point per check per cycle); any future "same cycle" grouping must not rely on
  that order.
- **R11 — metric name collision.** The rule id and the metric name are both
  `"smoke_check_failed"`. Harmless today (rule ids live in `incidents.rule_id`, metric
  names in `metric_points.metric_name`) but confusing; keep them identical so the
  alert/webhook payload and the metric can be joined by name.
- **R12 — no migration required.** `incidents.rule_id` is `String(100)`
  (`models/incident.py:87-89`), `IncidentEvidence` needs no new column, severity needs
  no enum change (only a Settings default). No Alembic revision is needed — do not
  write one.
- **R13 — registry file ownership.** `config/services.yaml` is owned by the registry
  slice; this slice must not edit it. Test fixtures should use a tmp YAML instead of
  editing the shipped file.

## EVIDENCE

Read-only inspection performed (no writes outside this file):

- `git show --stat a4c2e48` → registry + loader + `smoke_*` settings + `COPY config`
  in the Dockerfile + `apps/api/tests/test_smoke_registry.py`.
- `git show a4c2e48 -- apps/api/app/core/config.py` → the 8 `smoke_*` settings
  (now `config.py:240-254`).
- Full reads: `apps/api/app/services/detection.py` (791 lines),
  `apps/api/app/repositories/detection.py` (318), `apps/api/app/services/correlation.py`
  (322), `apps/api/app/services/incidents.py` (159),
  `apps/api/app/services/investigation.py` (evidence + summary sections),
  `apps/api/app/smoke/registry.py` (203), `apps/api/app/smoke/probe.py` (368),
  `apps/api/app/models/{incident,telemetry,deployment,base}.py`,
  `apps/api/app/schemas/{detection,enums,telemetry,validation}.py`,
  `apps/api/app/core/config.py`, `apps/api/app/services/alerting.py`,
  `apps/api/app/api/v1/endpoints/{detection,incidents,deployments,telemetry}.py`,
  `apps/api/tests/{conftest,test_detection,test_new_rules,test_lifecycle,test_incidents_api,test_migration,test_smoke_registry}.py`,
  `config/services.yaml`, `apps/api/app/providers/llm/mock.py`,
  `infra/docker/api.Dockerfile`, `infra/docker-compose.yml`, `Makefile`,
  `scripts/run_scheduler.py`, `scripts/run_detection.py`.
- Greps used for the pinned-count and call-site sweep: `evaluated_rules`
  (5 hits: 2 assertions to update, 3 schema/type definitions unaffected),
  `rule_id` (models, providers, correlation, services, schemas, tests),
  `RULE_TITLES` / `smoke` / `services.yaml` consumers, `severity` enum definitions
  and the `0001` CHECK constraint, `deployments_before` / `add_deployment_evidence` /
  `evidence_count` call sites, `correlate_evidence` call site
  (`detection.py:620-629`), `_maybe_auto_resolve` call site (`detection.py:705-711`).
- Confirmed absent: no `severity` value `high`/`medium` anywhere in
  `apps/api/app`, `apps/web/src`, `packages/contracts`.
- Confirmed current git state untouched: `git status --short` shows the pre-existing
  modified/untracked files from before this audit; no new entries were created by this
  task and nothing was staged/committed.

Verification command list for the implementation (not run here — read-only audit):

```bash
docker compose --env-file .env -f infra/docker-compose.yml build api
docker compose --env-file .env -f infra/docker-compose.yml run --rm api pytest tests/test_smoke_detection.py -q
docker compose --env-file .env -f infra/docker-compose.yml run --rm api pytest tests/test_detection.py tests/test_incidents_api.py tests/test_lifecycle.py tests/test_new_rules.py -q
make test-api && make test-eval
```
