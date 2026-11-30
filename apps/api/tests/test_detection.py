"""Deterministic detection and evidence correlation tests (T3).

These run against the real PostgreSQL test database configured in conftest.py.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select

from app.models import (
    DeploymentEvent,
    Incident,
    IncidentEvidence,
    MetricPoint,
    Service,
    TelemetryEvent,
)
from app.schemas.detection import DetectionRunRequest
from app.schemas.enums import Severity
from app.services import correlation, detection

BASE = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)
WINDOW = 300


def make_service(db, name: str = "checkout-api", environment: str = "demo") -> Service:
    service = Service(name=name, environment=environment)
    db.add(service)
    db.flush()
    return service


def add_http_requests(
    db,
    service: Service,
    *,
    ok: int,
    errors: int,
    start: datetime | None = None,
    step_seconds: int = 1,
) -> list[MetricPoint]:
    points: list[MetricPoint] = []
    cursor = start or BASE + timedelta(seconds=10)
    for status_class, count in (("2xx", ok), ("5xx", errors)):
        for _ in range(count):
            points.append(
                MetricPoint(
                    service_id=service.id,
                    metric_name="http_requests_total",
                    value=1.0,
                    unit="count",
                    recorded_at=cursor,
                    labels={
                        "route": "/api/checkout",
                        "method": "GET",
                        "status_class": status_class,
                    },
                )
            )
            cursor += timedelta(seconds=step_seconds)
    db.add_all(points)
    db.flush()
    return points


def add_durations(
    db,
    service: Service,
    values: list[float],
    *,
    start: datetime | None = None,
) -> list[MetricPoint]:
    cursor = start or BASE + timedelta(seconds=10)
    points = []
    for value in values:
        points.append(
            MetricPoint(
                service_id=service.id,
                metric_name="http_request_duration_ms",
                value=value,
                unit="ms",
                recorded_at=cursor,
                labels={"route": "/api/checkout"},
            )
        )
        cursor += timedelta(seconds=1)
    db.add_all(points)
    db.flush()
    return points


def add_pool(
    db,
    service: Service,
    used_values: list[float],
    *,
    max_value: float = 10.0,
    start: datetime | None = None,
) -> tuple[list[MetricPoint], list[MetricPoint]]:
    cursor = start or BASE + timedelta(seconds=10)
    used_points = []
    max_points = []
    for used in used_values:
        used_points.append(
            MetricPoint(
                service_id=service.id,
                metric_name="db_pool_used",
                value=used,
                unit="connections",
                recorded_at=cursor,
            )
        )
        max_points.append(
            MetricPoint(
                service_id=service.id,
                metric_name="db_pool_max",
                value=max_value,
                unit="connections",
                recorded_at=cursor,
            )
        )
        cursor += timedelta(seconds=1)
    db.add_all(used_points + max_points)
    db.flush()
    return used_points, max_points


def add_log(
    db,
    service: Service,
    *,
    occurred_at: datetime | None = None,
    error_type: str | None = "ConnectionTimeout",
    severity: Severity = Severity.ERROR,
    message: str = "database connection timeout",
) -> TelemetryEvent:
    attributes = {"error_type": error_type} if error_type is not None else {}
    event = TelemetryEvent(
        service_id=service.id,
        severity=severity,
        message=message,
        occurred_at=occurred_at or BASE + timedelta(seconds=20),
        attributes=attributes,
    )
    db.add(event)
    db.flush()
    return event


def run(db, **overrides) -> object:
    payload = DetectionRunRequest(
        **{
            "from": BASE,
            "to": BASE + timedelta(seconds=WINDOW),
            **overrides,
        }
    )
    return detection.run_detection(db, payload)


def result_for(response, rule: str, service: str | None = None):
    matches = [
        item
        for item in response.results
        if item.rule == rule and (service is None or item.service == service)
    ]
    assert len(matches) == 1, matches
    return matches[0]


def incident_state(db) -> list[tuple]:
    db.expire_all()
    incidents = db.scalars(select(Incident).order_by(Incident.fingerprint)).all()
    state = []
    for incident in incidents:
        evidence_count = db.scalar(
            select(func.count())
            .select_from(IncidentEvidence)
            .where(IncidentEvidence.incident_id == incident.id)
        )
        state.append(
            (
                str(incident.id),
                incident.fingerprint,
                incident.rule_id,
                incident.severity.value,
                incident.status.value,
                incident.occurrence_count,
                incident.started_at,
                incident.last_detected_at,
                evidence_count,
            )
        )
    return state


# --- Rule boundaries -------------------------------------------------------


def test_error_rate_exactly_ten_percent_does_not_trigger(db) -> None:
    service = make_service(db)
    add_http_requests(db, service, ok=18, errors=2)  # 2/20 == 10%

    response = run(db)

    item = result_for(response, detection.RULE_ERROR_RATE)
    assert item.triggered is False
    assert item.action == "not_triggered"
    assert "0.1000" in item.reason
    assert db.scalar(select(func.count()).select_from(Incident)) == 0


def test_error_rate_above_ten_percent_triggers(db) -> None:
    service = make_service(db)
    add_http_requests(db, service, ok=89, errors=10)  # 10/99 ~= 10.1%

    response = run(db)

    item = result_for(response, detection.RULE_ERROR_RATE)
    assert item.triggered is True
    assert item.action == "created"
    assert item.incident_id is not None
    incident = db.get(Incident, item.incident_id)
    assert incident.rule_id == detection.RULE_ERROR_RATE
    assert incident.occurrence_count == 1


def test_error_rate_below_minimum_sample_is_insufficient(db) -> None:
    service = make_service(db)
    add_http_requests(db, service, ok=5, errors=5)  # 50% but only 10 requests

    response = run(db)

    item = result_for(response, detection.RULE_ERROR_RATE)
    assert item.triggered is False
    assert item.action == "insufficient_sample"
    assert "insufficient sample" in item.reason
    assert db.scalar(select(func.count()).select_from(Incident)) == 0


def test_pool_ratio_at_threshold_does_not_trigger(db) -> None:
    service = make_service(db)
    add_pool(db, service, [8.0, 8.5, 8.8, 8.9, 9.0], max_value=10.0)  # ratio 0.90

    response = run(db)

    item = result_for(response, detection.RULE_DB_POOL)
    assert item.triggered is False
    assert item.action == "not_triggered"
    assert db.scalar(select(func.count()).select_from(Incident)) == 0


def test_pool_ratio_above_threshold_triggers(db) -> None:
    service = make_service(db)
    add_pool(db, service, [8.0, 8.5, 8.8, 9.0, 9.1], max_value=10.0)  # ratio 0.91

    response = run(db)

    item = result_for(response, detection.RULE_DB_POOL)
    assert item.triggered is True
    assert item.action == "created"
    assert "0.91" in item.reason

    reasons = list(
        db.scalars(
            select(IncidentEvidence.relevance_reason).where(
                IncidentEvidence.incident_id == item.incident_id
            )
        ).all()
    )
    assert any(reason.startswith("pool ratio 0.91 (9.1/10)") for reason in reasons)


def test_five_connection_timeout_logs_trigger_without_metrics(db) -> None:
    service = make_service(db)
    for offset in range(5):
        add_log(db, service, occurred_at=BASE + timedelta(seconds=10 + offset))

    response = run(db)

    item = result_for(response, detection.RULE_DB_POOL)
    assert item.triggered is True
    assert item.action == "created"
    assert "ConnectionTimeout" in item.reason
    incident = db.get(Incident, item.incident_id)
    assert incident.rule_id == detection.RULE_DB_POOL


def test_percentile_nearest_rank_uses_raw_samples() -> None:
    samples = [float(value) for value in range(1, 21)]  # 1..20

    # ceil(0.95 * 20) = 19 -> index 18 -> value 19 (no interpolation).
    assert detection.percentile_nearest_rank(samples, 0.95) == 19.0
    assert detection.percentile_nearest_rank([100.0], 0.95) == 100.0


# --- Idempotency and lifecycle --------------------------------------------


def test_repeated_run_creates_one_incident_and_identical_state(db) -> None:
    service = make_service(db)
    add_http_requests(db, service, ok=17, errors=3)
    add_durations(db, service, [120.0, 250.0, 900.0, 1500.0, 3200.0])
    add_log(db, service)
    db.add(
        DeploymentEvent(
            service_id=service.id,
            version="1.4.2",
            environment=service.environment,
            deployed_at=BASE + timedelta(seconds=5),
        )
    )
    db.flush()

    first = run(db)
    state_after_first = incident_state(db)
    db.expire_all()
    evidence_after_first = db.scalar(
        select(func.count()).select_from(IncidentEvidence)
    )

    second = run(db)
    state_after_second = incident_state(db)
    db.expire_all()
    evidence_after_second = db.scalar(
        select(func.count()).select_from(IncidentEvidence)
    )

    assert first.incidents_created == 2
    assert first.incidents_updated == 0
    assert second.incidents_created == 0
    assert second.incidents_updated == 0
    assert result_for(second, detection.RULE_ERROR_RATE).action == "unchanged"
    assert state_after_first == state_after_second
    assert evidence_after_first == evidence_after_second
    assert db.scalar(select(func.count()).select_from(Incident)) == 2


def test_new_data_increments_occurrence_and_never_lowers_severity(
    db, monkeypatch
) -> None:
    service = make_service(db)
    add_http_requests(db, service, ok=17, errors=3)

    first = run(db)
    incident_id = result_for(first, detection.RULE_ERROR_RATE).incident_id
    incident = db.get(Incident, incident_id)
    old_last_detected = incident.last_detected_at
    incident.severity = Severity.CRITICAL
    db.flush()

    # Newer anomalies arrive after the incident was last detected.
    add_http_requests(
        db,
        service,
        ok=0,
        errors=5,
        start=BASE + timedelta(seconds=400),
    )
    settings = detection.get_settings()
    monkeypatch.setattr(settings, "detection_error_rate_severity", Severity.ERROR)

    second = run(db, to=BASE + timedelta(seconds=500))
    db.expire_all()
    incident = db.get(Incident, incident_id)

    assert second.incidents_updated == 1
    assert incident.occurrence_count == 2
    assert incident.last_detected_at > old_last_detected
    assert incident.last_detected_at == BASE + timedelta(seconds=404)
    assert incident.severity == Severity.CRITICAL  # max(old, new) did not drop
    assert incident.started_at == BASE + timedelta(seconds=27)


def test_fingerprint_is_unique_per_service_environment_and_rule(db) -> None:
    prod = make_service(db, "checkout-api", "prod")
    staging = make_service(db, "checkout-api", "staging")
    payments = make_service(db, "payments-api", "prod")
    for service in (prod, staging, payments):
        add_http_requests(db, service, ok=17, errors=3)

    run(db)

    incidents = list(db.scalars(select(Incident)).all())
    assert len(incidents) == 3
    fingerprints = {incident.fingerprint for incident in incidents}
    assert len(fingerprints) == 3
    assert all(len(value) == 64 for value in fingerprints)
    expected = {
        detection.incident_fingerprint(
            service.id, service.environment, detection.RULE_ERROR_RATE
        )
        for service in (prod, staging, payments)
    }
    assert fingerprints == expected


# --- Evidence correlation --------------------------------------------------


def test_evidence_is_isolated_by_service_and_window(db) -> None:
    target = make_service(db)
    other = make_service(db, "payments-api", "demo")

    target_errors = add_http_requests(db, target, ok=17, errors=3)
    add_http_requests(db, other, ok=17, errors=3)
    add_durations(db, target, [200.0, 300.0])
    outside_before = add_durations(
        db, target, [9000.0], start=BASE - timedelta(seconds=50)
    )[0]
    outside_after = add_durations(
        db, target, [9000.0], start=BASE + timedelta(seconds=WINDOW + 50)
    )[0]
    inside_log = add_log(db, target)
    outside_log = add_log(
        db, target, occurred_at=BASE - timedelta(seconds=60)
    )
    add_log(db, other)

    response = run(db)
    target_item = result_for(
        response, detection.RULE_ERROR_RATE, service="checkout-api"
    )

    evidence = list(
        db.scalars(
            select(IncidentEvidence).where(
                IncidentEvidence.incident_id == target_item.incident_id
            )
        ).all()
    )
    assert evidence
    metric_ids = {row.metric_point_id for row in evidence if row.metric_point_id}
    log_ids = {row.telemetry_event_id for row in evidence if row.telemetry_event_id}

    assert outside_before.id not in metric_ids
    assert outside_after.id not in metric_ids
    assert {
        point.id
        for point in target_errors
        if point.labels.get("status_class") == "5xx"
    } <= metric_ids
    assert inside_log.id in log_ids
    assert outside_log.id not in log_ids

    for row in evidence:
        if row.metric_point_id is not None:
            point = db.get(MetricPoint, row.metric_point_id)
            assert point.service_id == target.id
            assert BASE <= point.recorded_at <= BASE + timedelta(seconds=WINDOW)
        if row.telemetry_event_id is not None:
            event = db.get(TelemetryEvent, row.telemetry_event_id)
            assert event.service_id == target.id
            assert BASE <= event.occurred_at <= BASE + timedelta(seconds=WINDOW)


def test_deployment_evidence_is_limited_to_ten_minutes_before_start(db) -> None:
    service = make_service(db)
    add_http_requests(db, service, ok=17, errors=3)  # first 5xx at BASE+27
    started_at = BASE + timedelta(seconds=27)

    inside = DeploymentEvent(
        service_id=service.id,
        version="v-in-window",
        environment=service.environment,
        deployed_at=started_at - timedelta(minutes=10),
    )
    too_old = DeploymentEvent(
        service_id=service.id,
        version="v-too-old",
        environment=service.environment,
        deployed_at=started_at - timedelta(minutes=11),
    )
    after = DeploymentEvent(
        service_id=service.id,
        version="v-after",
        environment=service.environment,
        deployed_at=started_at + timedelta(minutes=1),
    )
    db.add_all([inside, too_old, after])
    db.flush()

    response = run(db)
    item = result_for(response, detection.RULE_ERROR_RATE)
    incident = db.get(Incident, item.incident_id)
    assert incident.started_at == started_at

    deployment_evidence = list(
        db.scalars(
            select(IncidentEvidence).where(
                IncidentEvidence.incident_id == incident.id,
                IncidentEvidence.deployment_event_id.is_not(None),
            )
        ).all()
    )
    deployment_ids = {row.deployment_event_id for row in deployment_evidence}
    assert deployment_ids == {inside.id}
    reason = deployment_evidence[0].relevance_reason
    assert "deployment v-in-window 10m before incident" in reason
    assert "not causal proof" in reason


def test_evidence_is_not_duplicated_on_rerun(db) -> None:
    service = make_service(db)
    add_http_requests(db, service, ok=17, errors=3)
    add_durations(db, service, [100.0, 200.0])
    add_log(db, service)

    run(db)
    db.expire_all()
    first_evidence_ids = set(
        db.scalars(select(IncidentEvidence.id)).all()
    )

    run(db)
    db.expire_all()
    second_evidence_ids = set(
        db.scalars(select(IncidentEvidence.id)).all()
    )

    assert first_evidence_ids == second_evidence_ids
    assert len(first_evidence_ids) == len(second_evidence_ids)


def test_evidence_limits_are_enforced_per_source_type(db) -> None:
    """100+ candidates per source type must stop at the configured limits."""

    service = make_service(db)
    # 100 used + 100 max samples = 200 metric candidates.
    add_pool(db, service, used_values=[10.0] * 100, max_value=10.0)
    # 100 ConnectionTimeout logs -> at most 30 log evidence rows.
    for offset in range(100):
        add_log(db, service, occurred_at=BASE + timedelta(seconds=10 + offset))
    # 10 deployments in the correlation window -> at most 5 evidence rows.
    for offset in range(10):
        db.add(
            DeploymentEvent(
                service_id=service.id,
                version=f"v-{offset}",
                environment=service.environment,
                deployed_at=BASE - timedelta(seconds=60) + timedelta(seconds=offset),
            )
        )
    db.flush()

    response = run(db)
    item = result_for(response, detection.RULE_DB_POOL)
    assert item.triggered is True

    evidence = list(
        db.scalars(
            select(IncidentEvidence).where(
                IncidentEvidence.incident_id == item.incident_id
            )
        )
    )
    metric_ids = [
        row.metric_point_id for row in evidence if row.metric_point_id is not None
    ]
    log_ids = [
        row.telemetry_event_id
        for row in evidence
        if row.telemetry_event_id is not None
    ]
    deployment_ids = [
        row.deployment_event_id
        for row in evidence
        if row.deployment_event_id is not None
    ]

    assert len(metric_ids) == 30
    assert len(log_ids) == 30
    assert len(deployment_ids) == 5
    assert len(set(metric_ids)) == len(metric_ids)
    assert len(set(log_ids)) == len(log_ids)
    assert len(set(deployment_ids)) == len(deployment_ids)


def test_evidence_grows_up_to_limit_and_rerun_is_idempotent(db) -> None:
    service = make_service(db)
    for offset in range(10):
        add_log(db, service, occurred_at=BASE + timedelta(seconds=10 + offset))

    first = run(db)
    item = result_for(first, detection.RULE_DB_POOL)
    assert first.incidents_created == 1
    assert first.incidents_updated == 0
    incident_id = item.incident_id
    assert (
        db.scalar(
            select(func.count())
            .select_from(IncidentEvidence)
            .where(
                IncidentEvidence.incident_id == incident_id,
                IncidentEvidence.telemetry_event_id.is_not(None),
            )
        )
        == 10
    )

    # Newer anomalies arrive within the same window. Evidence should grow only
    # up to the log limit, and the incident should be reported as updated.
    for offset in range(50):
        add_log(db, service, occurred_at=BASE + timedelta(seconds=100 + offset))

    second = run(db)
    assert second.incidents_created == 0
    assert second.incidents_updated == 1
    assert result_for(second, detection.RULE_DB_POOL).action == "updated"

    db.expire_all()
    evidence_pairs = list(
        db.execute(
            select(
                IncidentEvidence.incident_id,
                IncidentEvidence.telemetry_event_id,
            ).where(
                IncidentEvidence.incident_id == incident_id,
                IncidentEvidence.telemetry_event_id.is_not(None),
            )
        ).all()
    )
    assert len(evidence_pairs) == 30
    assert len(set(evidence_pairs)) == 30
    state_after_second = incident_state(db)

    # An identical rerun changes neither evidence nor incident state.
    third = run(db)
    assert third.incidents_created == 0
    assert third.incidents_updated == 0
    assert result_for(third, detection.RULE_DB_POOL).action == "unchanged"
    db.expire_all()
    assert incident_state(db) == state_after_second
    assert (
        db.scalar(
            select(func.count())
            .select_from(IncidentEvidence)
            .where(IncidentEvidence.incident_id == incident_id)
        )
        == 30
    )


def test_detection_has_no_llm_or_external_network_dependency() -> None:
    for module in (detection, correlation):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for forbidden in (
            "import httpx",
            "import requests",
            "from openai",
            "import openai",
            "anthropic",
            "providers.llm",
        ):
            assert forbidden not in source, f"{module.__name__} contains {forbidden}"
