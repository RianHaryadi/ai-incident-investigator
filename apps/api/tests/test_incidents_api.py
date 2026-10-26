"""Incident read API and detection endpoint contract tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import (
    Incident,
    IncidentEvidence,
    MetricPoint,
    Service,
    TelemetryEvent,
)
from app.schemas.enums import IncidentStatus, Severity

BASE = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)


def make_service(db, name: str, environment: str = "demo") -> Service:
    service = Service(name=name, environment=environment)
    db.add(service)
    db.flush()
    return service


def make_incident(
    db,
    service: Service,
    *,
    rule_id: str,
    severity: Severity,
    status: IncidentStatus,
    started_at: datetime,
) -> Incident:
    incident = Incident(
        service_id=service.id,
        title=f"Incident for {rule_id}",
        severity=severity,
        status=status,
        started_at=started_at,
        rule_id=rule_id,
        occurrence_count=1,
        last_detected_at=started_at,
        fingerprint=f"{service.name}-{service.environment}-{rule_id}",
    )
    db.add(incident)
    db.flush()
    return incident


def test_incident_list_filters_and_pagination(client, db) -> None:
    checkout = make_service(db, "checkout-api")
    payments = make_service(db, "payments-api")
    first = make_incident(
        db,
        checkout,
        rule_id="error_rate_spike",
        severity=Severity.CRITICAL,
        status=IncidentStatus.OPEN,
        started_at=BASE,
    )
    make_incident(
        db,
        checkout,
        rule_id="db_pool_exhaustion",
        severity=Severity.WARNING,
        status=IncidentStatus.RESOLVED,
        started_at=BASE + timedelta(minutes=5),
    )
    make_incident(
        db,
        payments,
        rule_id="error_rate_spike",
        severity=Severity.ERROR,
        status=IncidentStatus.INVESTIGATING,
        started_at=BASE + timedelta(minutes=10),
    )
    db.commit()

    response = client.get("/api/v1/incidents")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["limit"] == 20
    assert body["offset"] == 0
    assert len(body["items"]) == 3
    # Newest first.
    assert body["items"][0]["service"]["name"] == "payments-api"

    response = client.get("/api/v1/incidents", params={"status": "open"})
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["id"] == str(first.id)

    response = client.get("/api/v1/incidents", params={"severity": "warning"})
    assert response.json()["total"] == 1

    response = client.get(
        "/api/v1/incidents", params={"service_id": str(checkout.id)}
    )
    assert response.json()["total"] == 2

    response = client.get("/api/v1/incidents", params={"limit": 1, "offset": 1})
    body = response.json()
    assert body["total"] == 3
    assert body["limit"] == 1
    assert body["offset"] == 1
    assert len(body["items"]) == 1

    response = client.get(
        "/api/v1/incidents",
        params={
            "from": BASE.isoformat(),
            "to": (BASE + timedelta(minutes=6)).isoformat(),
        },
    )
    assert response.json()["total"] == 2


def test_incident_detail_reports_evidence_count(client, db) -> None:
    service = make_service(db, "checkout-api")
    incident = make_incident(
        db,
        service,
        rule_id="error_rate_spike",
        severity=Severity.CRITICAL,
        status=IncidentStatus.OPEN,
        started_at=BASE,
    )
    metric = MetricPoint(
        service_id=service.id,
        metric_name="http_requests_total",
        value=1.0,
        unit="count",
        recorded_at=BASE,
        labels={"status_class": "5xx", "route": "/api/checkout", "method": "GET"},
    )
    event = TelemetryEvent(
        service_id=service.id,
        severity=Severity.ERROR,
        message="boom",
        occurred_at=BASE,
        attributes={},
    )
    db.add_all([metric, event])
    db.flush()
    db.add_all(
        [
            IncidentEvidence(
                incident_id=incident.id, metric_point_id=metric.id
            ),
            IncidentEvidence(
                incident_id=incident.id, telemetry_event_id=event.id
            ),
        ]
    )
    db.commit()

    response = client.get(f"/api/v1/incidents/{incident.id}")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(incident.id)
    assert body["evidence_count"] == 2
    assert body["service"] == {"name": "checkout-api", "environment": "demo"}
    assert body["rule_id"] == "error_rate_spike"
    assert isinstance(body["fingerprint"], str)


def test_incident_not_found_uses_blueprint_error_envelope(client) -> None:
    response = client.get("/api/v1/incidents/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "INCIDENT_NOT_FOUND"
    assert body["error"]["message"] == "Incident not found"
    assert body["error"]["request_id"].startswith("req_")


def test_detection_endpoint_accepts_empty_body_and_is_idempotent(client, db) -> None:
    service = make_service(db, "checkout-api")
    points = []
    for index in range(20):
        status_class = "5xx" if index < 3 else "2xx"
        points.append(
            MetricPoint(
                service_id=service.id,
                metric_name="http_requests_total",
                value=1.0,
                unit="count",
                recorded_at=BASE + timedelta(seconds=10 + index),
                labels={
                    "route": "/api/checkout",
                    "method": "GET",
                    "status_class": status_class,
                },
            )
        )
    db.add_all(points)
    db.commit()

    params = {
        "from": BASE.isoformat(),
        "to": (BASE + timedelta(seconds=300)).isoformat(),
    }
    first = client.post("/api/v1/detection/run", json=params)
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["incidents_created"] == 1
    assert first_body["incidents_updated"] == 0
    assert first_body["evaluated_services"] == 1
    assert first_body["evaluated_rules"] == 2

    second = client.post("/api/v1/detection/run", json=params)
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["incidents_created"] == 0
    assert second_body["incidents_updated"] == 0

    incidents = list(db.scalars(select(Incident)).all())
    assert len(incidents) == 1


def test_detection_endpoint_accepts_no_body(client, db) -> None:
    make_service(db, "checkout-api")
    db.commit()

    response = client.post("/api/v1/detection/run")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["evaluated_services"] == 1
    assert body["evaluated_rules"] == 2
    assert body["incidents_created"] == 0


def test_detection_endpoint_rejects_invalid_window(client) -> None:
    response = client.post(
        "/api/v1/detection/run",
        json={
            "from": BASE.isoformat(),
            "to": BASE.isoformat(),
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    response = client.post(
        "/api/v1/detection/run",
        json={
            "from": (BASE + timedelta(seconds=10)).isoformat(),
            "to": BASE.isoformat(),
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
