"""Scenario A runner tests (T4).

These tests exercise the real runner module (``scripts/run_scenario.py``) and a
real PostgreSQL database through the existing fixtures. Ingestion goes through
the FastAPI app via ``TestClient`` exactly like production traffic; only the
cleanup assertions read the database directly.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.models import (
    DeploymentEvent,
    Incident,
    IncidentEvidence,
    MetricPoint,
    Service,
    TelemetryEvent,
)
from app.schemas.enums import IncidentStatus, Severity
from scripts import run_scenario as runner

SCENARIO_ID = "db_pool_exhaustion"
BASE = datetime(2026, 10, 22, 23, 0, tzinfo=timezone.utc)
TEST_API_URL = "http://testserver"

# docs/metric-taxonomy.md (FROZEN) — hardcoded on purpose so a silent rename
# in the runner fails this test instead of quietly drifting from the contract.
TAXONOMY = {
    "http_requests_total": "count",
    "http_request_duration_ms": "ms",
    "db_pool_used": "connections",
    "db_pool_max": "connections",
}


def load() -> runner.Scenario:
    return runner.load_scenario(SCENARIO_ID)


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def generate(seed: int = 7, duration: int | None = None) -> runner.GeneratedTelemetry:
    return runner.generate_telemetry(
        load(), seed=seed, base_time=BASE, duration_seconds=duration
    )


def ingest(client, generated) -> dict:
    return runner.ingest(client, generated, api_url=TEST_API_URL)


# --- determinism ------------------------------------------------------------


def test_generation_is_deterministic_for_same_seed_and_base_time() -> None:
    first = generate(seed=7)
    second = generate(seed=7)

    assert first.metrics == second.metrics
    assert first.logs == second.logs
    assert first.deployments == second.deployments
    assert first.aggregates == second.aggregates
    assert first.run_id == second.run_id
    assert first.window_from == second.window_from
    assert first.window_to == second.window_to


def test_different_seed_changes_payloads_and_aggregates() -> None:
    first = generate(seed=7)
    other = generate(seed=8)

    assert first.metrics != other.metrics
    assert first.aggregates != other.aggregates
    assert first.run_id != other.run_id


# --- ground-truth isolation -------------------------------------------------


def test_payloads_never_contain_ground_truth() -> None:
    scenario = load()
    generated = generate()

    payloads = [*generated.logs, *generated.metrics, *generated.deployments]
    assert payloads
    serialized = json.dumps(payloads)

    ground_truth = scenario.ground_truth
    assert ground_truth["root_cause"] == "database_connection_pool_exhaustion"

    forbidden = {"ground_truth", "root_cause", ground_truth["root_cause"]}
    for value in forbidden:
        assert value not in serialized

    # Other ground-truth values must not leak either. ``affected_service`` is
    # the legitimate service identity of the telemetry, so it may only appear
    # as ``service_name``.
    for key, value in ground_truth.items():
        if key == "affected_service":
            continue
        assert str(value) not in serialized

    for payload in payloads:
        assert "ground_truth" not in payload
        assert payload.get("service_name") == ground_truth["affected_service"]
        assert payload.get("environment") == scenario.environment


# --- cleanup isolation ------------------------------------------------------


def test_cleanup_deletes_only_this_run_window_and_service(client, db) -> None:
    generated = generate(seed=7)
    ingest(client, generated)

    target = db.scalar(
        select(Service).where(
            Service.name == generated.scenario.service_name,
            Service.environment == generated.scenario.environment,
        )
    )
    assert target is not None

    # Another service in the same window: must survive.
    other = Service(name="payments-api", environment="demo")
    db.add(other)
    db.flush()
    in_window = generated.window_from + timedelta(seconds=30)
    db.add_all(
        [
            TelemetryEvent(
                service_id=other.id,
                severity=Severity.ERROR,
                message="other service error",
                occurred_at=in_window,
                attributes={},
            ),
            MetricPoint(
                service_id=other.id,
                metric_name="http_requests_total",
                value=1.0,
                unit="count",
                recorded_at=in_window,
                labels={"route": "/api/pay", "method": "POST", "status_class": "5xx"},
            ),
        ]
    )

    # Same service + environment but before the run window: must survive.
    before = generated.window_from - timedelta(seconds=1)
    db.add_all(
        [
            TelemetryEvent(
                service_id=target.id,
                severity=Severity.ERROR,
                message="outside window log",
                occurred_at=before,
                attributes={},
            ),
            MetricPoint(
                service_id=target.id,
                metric_name="db_pool_used",
                value=3.0,
                unit="connections",
                recorded_at=before,
                labels={},
            ),
            DeploymentEvent(
                service_id=target.id,
                version="outside-window",
                environment=generated.scenario.environment,
                deployed_at=before,
            ),
        ]
    )

    # Same name but a different environment: must survive.
    staging = Service(name=generated.scenario.service_name, environment="staging")
    db.add(staging)
    db.flush()
    db.add(
        TelemetryEvent(
            service_id=staging.id,
            severity=Severity.ERROR,
            message="staging log",
            occurred_at=in_window,
            attributes={},
        )
    )
    db.commit()

    target_window_metrics = db.scalar(
        select(func.count())
        .select_from(MetricPoint)
        .where(
            MetricPoint.service_id == target.id,
            MetricPoint.recorded_at >= generated.window_from,
            MetricPoint.recorded_at <= generated.window_to,
        )
    )
    assert target_window_metrics == generated.aggregates["metric_points"]

    result = runner.cleanup_run(
        generated.scenario,
        window_from=generated.window_from,
        window_to=generated.window_to,
    )

    assert result["deleted"]["metric_points"] == generated.aggregates["metric_points"]
    assert result["deleted"]["telemetry_events"] == generated.aggregates["log_events"]

    db.expire_all()
    assert (
        db.scalar(
            select(func.count())
            .select_from(MetricPoint)
            .where(
                MetricPoint.service_id == target.id,
                MetricPoint.recorded_at >= generated.window_from,
                MetricPoint.recorded_at <= generated.window_to,
            )
        )
        == 0
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(TelemetryEvent)
            .where(
                TelemetryEvent.service_id == target.id,
                TelemetryEvent.occurred_at >= generated.window_from,
                TelemetryEvent.occurred_at <= generated.window_to,
            )
        )
        == 0
    )

    # Other service and out-of-window rows are untouched.
    assert (
        db.scalar(
            select(func.count())
            .select_from(MetricPoint)
            .where(MetricPoint.service_id == other.id)
        )
        == 1
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(TelemetryEvent)
            .where(TelemetryEvent.service_id == other.id)
        )
        == 1
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(MetricPoint)
            .where(MetricPoint.service_id == target.id)
        )
        == 1
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(TelemetryEvent)
            .where(TelemetryEvent.service_id == target.id)
        )
        == 1
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(DeploymentEvent)
            .where(DeploymentEvent.service_id == target.id)
        )
        == 1
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(TelemetryEvent)
            .where(TelemetryEvent.service_id == staging.id)
        )
        == 1
    )


# --- end to end -------------------------------------------------------------


def test_scenario_triggers_db_pool_incident_and_is_idempotent(client, db) -> None:
    generated = generate(seed=7)
    ingest_summary = ingest(client, generated)
    assert ingest_summary["metrics"]["rejected"] == 0
    assert ingest_summary["logs"]["rejected"] == 0
    assert (
        ingest_summary["metrics"]["accepted"]
        == generated.aggregates["metric_points"]
    )

    detection_body = {
        "service_name": generated.scenario.service_name,
        "environment": generated.scenario.environment,
        "from": runner._iso(generated.window_from),
        "to": runner._iso(generated.window_to),
    }
    response = client.post("/api/v1/detection/run", json=detection_body)
    assert response.status_code == 200, response.text
    data = response.json()

    db_pool_results = [
        item for item in data["results"] if item["rule"] == "db_pool_exhaustion"
    ]
    assert len(db_pool_results) == 1
    assert db_pool_results[0]["triggered"] is True
    assert db_pool_results[0]["action"] == "created"
    incident_id = db_pool_results[0]["incident_id"]
    assert incident_id

    # Error rate rule should also fire from the same window.
    error_results = [
        item for item in data["results"] if item["rule"] == "error_rate_spike"
    ]
    assert error_results and error_results[0]["triggered"] is True

    detail = client.get(f"/api/v1/incidents/{incident_id}")
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["rule_id"] == "db_pool_exhaustion"
    assert detail_body["service"]["name"] == "checkout-api"
    assert detail_body["service"]["environment"] == "demo"
    assert detail_body["evidence_count"] > 0

    # Incident detail exposes the count; the evidence sources themselves are
    # checked directly because T3 does not ship a dedicated evidence endpoint.
    evidence = list(
        db.scalars(
            select(IncidentEvidence).where(
                IncidentEvidence.incident_id == detail_body["id"]
            )
        )
    )
    assert any(row.metric_point_id is not None for row in evidence)
    assert any(row.telemetry_event_id is not None for row in evidence)

    incident_uuid = detail_body["id"]
    rerun = client.post("/api/v1/detection/run", json=detection_body)
    assert rerun.status_code == 200, rerun.text
    rerun_data = rerun.json()
    rerun_pool = [
        item for item in rerun_data["results"] if item["rule"] == "db_pool_exhaustion"
    ]
    assert rerun_pool[0]["action"] == "unchanged"

    db.expire_all()
    active = db.scalars(
        select(Incident).where(
            Incident.rule_id == "db_pool_exhaustion",
            Incident.status.not_in(
                [IncidentStatus.RESOLVED, IncidentStatus.CLOSED]
            ),
        )
    ).all()
    assert len(active) == 1
    assert str(active[0].id) == incident_uuid


# --- scenario contract ------------------------------------------------------


def test_scenario_yaml_is_valid_and_matches_taxonomy() -> None:
    scenario = load()

    assert scenario.id == SCENARIO_ID
    assert scenario.duration_seconds > 0
    assert scenario.ground_truth["root_cause"] == "database_connection_pool_exhaustion"
    assert scenario.ground_truth["affected_service"] == "checkout-api"
    assert scenario.expected["incident_rule"] == "db_pool_exhaustion"
    assert scenario.expected["evidence_types"] == ["metric", "log"]

    generated = generate(seed=scenario.seed)
    metric_names = {point["metric_name"] for point in generated.metrics}
    assert metric_names <= set(TAXONOMY)
    for point in generated.metrics:
        assert point["unit"] == TAXONOMY[point["metric_name"]]
        assert point["service_name"] == "checkout-api"
        assert point["environment"] == "demo"

    # No deployment events for Scenario A (that is Scenario C).
    assert generated.deployments == []

    aggregates = generated.aggregates
    assert aggregates["request_count"] >= 20
    assert aggregates["error_rate"] > 0.10
    assert aggregates["p95_latency_ms"] > 2000
    assert aggregates["max_pool_ratio"] == 1.0
    assert aggregates["connection_timeout_logs"] >= 5
    assert aggregates["log_events"] >= 5

    window_from = generated.window_from
    window_to = generated.window_to
    assert window_from == BASE - timedelta(seconds=scenario.duration_seconds)
    for point in generated.metrics:
        assert window_from <= parse_ts(point["recorded_at"]) <= window_to
    for event in generated.logs:
        occurred_at = parse_ts(event["occurred_at"])
        assert window_from <= occurred_at <= window_to
        assert event["attributes"]["route"] == "/api/checkout"
        assert event["attributes"]["error_type"] == "ConnectionTimeout"
        assert event["severity"] in ("error", "critical")

    pool_used = [
        point["value"]
        for point in generated.metrics
        if point["metric_name"] == "db_pool_used"
    ]
    assert len(pool_used) >= 5
    assert max(pool_used) == max(
        point["value"]
        for point in generated.metrics
        if point["metric_name"] == "db_pool_max"
    )
