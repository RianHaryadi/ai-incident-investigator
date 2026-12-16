STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.
- Audit stayed read-only except this permitted artifact. No source/test/git mutation, DB/network, deploy, push, or secret access.

## VERSIONSTORE CURRENT+TEST+FIX

Current implementation: `apps/api/app/smoke/probe.py:341-392`.

Flow:
- `VersionStore.get()` and `set()` call `load()`: `apps/api/app/smoke/probe.py:376-383`.
- `load()` reads file, catches only missing file and JSON decode error, then unconditionally executes `decoded.items()`: `apps/api/app/smoke/probe.py:356-374`.
- Valid JSON object works; values of type string/int/float become strings, other values are dropped.
- Valid JSON list/scalar (`[]`, `null`, `"v1"`, `42`, `true`) does not raise during `json.loads`, then crashes at `.items()` with `AttributeError` because decoded value is not a dict.
- Corrupt JSON text is already treated as empty via `except ValueError`: `apps/api/app/smoke/probe.py:365-369`.

Minimum TDD test in `apps/api/tests/test_smoke_probe.py`:

```python
@pytest.mark.parametrize("raw", ["[]", "null", '"v1"', "42", "true"])
def test_version_store_treats_valid_non_object_json_as_empty_baseline(tmp_path, raw):
    path = tmp_path / "versions.json"
    path.write_text(raw, encoding="utf-8")
    service = make_service()
    check = service.checks[0]
    store = VersionStore(path)

    assert store.get(service, check) is None
    store.set(service, check, "2.0.0")

    assert json.loads(path.read_text()) == {
        "demo-svc|prod|health": "2.0.0"
    }
```

This proves all required behavior:
- valid non-dict JSON becomes empty state;
- first observed version is a baseline;
- state is overwritten with normal object form;
- no deployment is implied by `VersionStore` itself.

Runner-level companion test in `apps/api/tests/test_smoke_runner.py` is optional but stronger:
- prewrite `[]` state;
- successful versioned first probe through `handle_version`;
- assert zero deployment POSTs and rewritten state contains baseline.
- Existing baseline policy is `handle_version`: missing previous value calls `store.set(...)` then returns without `post_deployment`: `scripts/run_smoke.py:227-245`.

Minimum fix in `VersionStore.load()` after `json.loads`:

```python
if not isinstance(decoded, dict):
    self._data = {}
    return
```

Then existing comprehension remains unchanged. No schema, runner, or exception broadening needed.

Focused command after implementation:

```bash
pytest tests/test_smoke_probe.py tests/test_smoke_runner.py -q
```

## RETENTION FINDING

No production retention, TTL, pruning, partition drop, scheduled delete, or cleanup job exists for `metric_points`.

Search covered:
- production app models/repositories/services/config;
- all migrations;
- scheduler and scripts;
- local/production Compose;
- README and docs;
- eval harness.

The only deletion paths found are non-production scoped cleanup:

1. Scenario cleanup:
   - `scripts/run_scenario.py:1167-1235`.
   - Deletes `TelemetryEvent`, `MetricPoint`, `DeploymentEvent` for scenario service/environment and explicit inclusive time window.
   - Invoked only via scenario `--cleanup`; Make exposes it at `Makefile:133-134`.
   - Docs explicitly describe demo cleanup: `docs/api.md:652-696`, `README.md:310-339`.
   - Not a global/production retention policy.

2. Eval cleanup:
   - `eval/harness.py:224-230,307,322`.
   - Deletes `Service` rows whose names match `eval-%`; dependent metric rows disappear by cascade.
   - Dataset enforces eval service prefix: `eval/dataset.py:135`.
   - Not production retention.

3. Test fixture truncation is test-only and not production behavior (referenced in README at `README.md:436`).

Production scheduler only runs detection and heartbeat checks; it never deletes data: `scripts/run_scheduler.py:131-176`.
Production/local Compose scheduler configuration contains intervals/window only, no retention setting: `infra/docker-compose.prod.yml:170-186`; `infra/docker-compose.yml:192-211`.
`apps/api/app/core/config.py` has no metric retention/batch fields; search found smoke interval settings only around `apps/api/app/core/config.py:275-283`.

## GROWTH LOCATION

Table/model:
- SQLAlchemy model `MetricPoint`: `apps/api/app/models/telemetry.py:59-83`.
- Table name `metric_points`: `apps/api/app/models/telemetry.py:60`.
- Columns: UUID id and created_at mixins, service FK, metric name, float value, unit, timestamptz `recorded_at`, JSONB labels: `apps/api/app/models/telemetry.py:59-83`.
- FK service uses `ON DELETE CASCADE`: `apps/api/app/models/telemetry.py:70-73`.

Migration:
- Created in initial migration: `apps/api/migrations/versions/0001_initial_schema.py:100-127`.
- One production query index: `ix_metric_points_service_metric_recorded_at(service_id, metric_name, recorded_at)`: migration lines `123-127`; model lines `61-68`.
- Incident evidence FK references metric point with `ON DELETE CASCADE`: migration `apps/api/migrations/versions/0001_initial_schema.py:201-254`, specifically `229-231`; model reference `apps/api/app/models/incident.py:155`.
- Consequence: pruning a metric point also deletes linked `incident_evidence` rows. Retention design must explicitly accept loss of incident evidence or preserve referenced rows.

Insert path:
1. HTTP endpoint `POST /api/v1/telemetry/metrics`: `apps/api/app/api/v1/endpoints/telemetry.py:62-74`.
2. Service validates every point and loops over accepted input: `apps/api/app/services/telemetry.py:161-180`.
3. Repository constructs/adds one ORM row per point: `apps/api/app/repositories/telemetry.py:39-58`.
4. Batch commits once: `apps/api/app/services/telemetry.py:188-189`.

Continuous growth drivers:
- Smoke runner emits one `smoke_runner_heartbeat` point per registry service every cycle plus two points per due check (`smoke_check_failed`, `smoke_check_duration_ms`): `scripts/run_smoke.py:300-360`; metric construction in `apps/api/app/smoke/probe.py:291-338`.
- Critical checks default every 60s; standard every 300s: `apps/api/app/core/config.py:275-278` and runner scheduling `scripts/run_smoke.py:333-356`.
- Log forwarder creates request and duration metrics from application traffic; search confirms `scripts/log_forwarder.py` is another continuous producer.
- Scenario/eval producers are bounded/dev paths, not main production growth.
- API accepts arbitrary known/unknown metric names, so any authenticated producer can add rows continuously.

Approximate smoke-only row rate formula:

```text
per cycle heartbeat rows = number of registry services
per due check = 2 metric rows
rows/day ≈ Σservices(86400 / runner_cycle_seconds)
           + Σchecks(2 * 86400 / tier_interval_seconds)
```

Actual runner loop sleeps 5 seconds by default while due scheduling controls probes; heartbeat is emitted every loop for every service. Therefore heartbeat volume can dominate: each service can produce ~17,280 heartbeat rows/day at a 5-second loop, independent of 60s/300s probe tiers. This is visible in `scripts/run_smoke.py:317-360` (heartbeat every cycle) and default sleep in runner constants/run loop.

## PROPOSAL

Do not implement during this audit. Practical minimum production design:

1. Configuration:
   - `METRIC_RETENTION_DAYS` positive integer, suggested default chosen by operator/product (for example 30; assumption, not current contract).
   - `METRIC_RETENTION_BATCH_SIZE`, e.g. 5,000–20,000.
   - Optional `METRIC_RETENTION_INTERVAL_SECONDS`, e.g. hourly/daily.
   - Explicit policy for referenced metric evidence: preserve referenced points, or accept cascade deletion. Recommended minimum: preserve referenced points so historical incident reports remain evidence-grounded.

2. Query/index:
   - Current composite index starts with `service_id, metric_name`; it does not efficiently support global `WHERE recorded_at < cutoff` pruning.
   - Add migration index on `metric_points(recorded_at, id)` for cutoff scan and deterministic batched deletion.
   - If preserving evidence, delete only rows without matching `incident_evidence.metric_point_id`.

3. Batched delete:
   - Select oldest candidate IDs ordered by `(recorded_at, id)` with `LIMIT batch_size`.
   - Delete those IDs and commit each batch.
   - Repeat until fewer than batch size or runtime/deadline reached.
   - PostgreSQL shape can use CTE/subquery; ORM implementation must parameterize cutoff/batch size.
   - Emit counts/duration, never labels or values.

4. Scheduling:
   - Add a dedicated maintenance script/service or maintenance call in existing scheduler with explicit isolation from detection failures.
   - Prefer one-shot maintenance command invoked by platform cron/Compose profile over coupling deletion into every detection cycle.
   - Advisory lock or single-worker guarantee prevents concurrent cleaners.
   - Failure must rollback current batch and not stop detection/smoke loops.

5. Tests:
   - old unreferenced points deleted;
   - recent points retained;
   - referenced old metric evidence retained (recommended policy);
   - exact cutoff boundary pinned;
   - batch limit/order/repeat behavior;
   - two services/metric names handled;
   - disabled/invalid retention setting behavior;
   - index/migration contract;
   - cleanup idempotency and no log/deployment deletion.

6. Operational prerequisite:
   - Measure current row count, oldest/newest `recorded_at`, daily insertion rate, table/index size, and percentage referenced before choosing days/batch/cadence.
   - Consider reducing heartbeat production frequency separately; retention controls storage, not unnecessary write amplification.

## ASSUMPTIONS

- “Production retention absent” means no automatic broad production lifecycle for `metric_points`; scenario/eval/test deletion is intentionally excluded.
- Suggested values (30 days, batch sizes, hourly/daily cadence) are proposals only, not verified requirements.
- Preserving referenced evidence is recommended because current FK cascades deletion into `incident_evidence`; product may explicitly choose otherwise.
- No current partitioning exists. Partitioning could help at large scale but is not minimum code and should follow measured volume.
- No database statistics or real environment were read; growth estimate is formula-based from code defaults.
