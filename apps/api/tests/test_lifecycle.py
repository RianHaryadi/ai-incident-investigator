"""Incident lifecycle: acknowledge, resolve, auto-resolve (arah 1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.models import Incident, MetricPoint, Service
from app.schemas.detection import DetectionRunRequest
from app.schemas.enums import IncidentStatus
from app.schemas.incidents import IncidentActionIn
from app.services import detection, incidents as incident_service

BASE = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)
WINDOW = 300


def make_service(db, name: str = "checkout-api", environment: str = "demo"):
    service = Service(name=name, environment=environment)
    db.add(service)
    db.flush()
    return service


def add_http_requests(db, service, *, ok: int, errors: int, start=None):
    cursor = start or BASE + timedelta(seconds=10)
    points = []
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
            cursor += timedelta(seconds=1)
    db.add_all(points)
    db.flush()


def run(db, **overrides):
    data = {"from": BASE, "to": BASE + timedelta(seconds=WINDOW)}
    data.update(overrides)
    return detection.run_detection(db, DetectionRunRequest.model_validate(data))


def test_acknowledge_transitions_open_to_investigating(db):
    service = make_service(db)
    add_http_requests(db, service, ok=17, errors=3)
    response = run(db)
    created = [i for i in response.results if i.action == "created"]
    assert created, response.results
    incident_id = created[0].incident_id
    assert incident_id is not None

    detail = incident_service.acknowledge_incident(
        db, incident_id, IncidentActionIn(actor="kenny", note="lihat dulu")
    )
    assert detail.status == IncidentStatus.INVESTIGATING
    row = db.get(Incident, incident_id)
    assert row.acknowledged_by == "kenny"
    assert row.acknowledged_at is not None


def test_resolve_and_double_resolve_409(db):
    service = make_service(db)
    add_http_requests(db, service, ok=17, errors=3)
    response = run(db)
    created_ids = [i.incident_id for i in response.results if i.action == "created"]
    assert created_ids and created_ids[0] is not None
    incident_id = created_ids[0]

    detail = incident_service.resolve_incident(
        db, incident_id, IncidentActionIn(actor="kenny", note="pool dinaikkan")
    )
    assert detail.status == IncidentStatus.RESOLVED
    assert detail.resolved_at is not None
    row = db.get(Incident, incident_id)
    assert row.resolved_by == "kenny"
    assert row.resolution_note == "pool dinaikkan"

    try:
        incident_service.resolve_incident(
            db, incident_id, IncidentActionIn(actor="kenny")
        )
    except Exception as exc:
        assert getattr(exc, "code", "") == "INCIDENT_ALREADY_RESOLVED"
    else:
        raise AssertionError("second resolve should 409")


def test_acknowledge_resolved_409_and_new_incident_after_resolve(db):
    service = make_service(db)
    add_http_requests(db, service, ok=17, errors=3)
    response = run(db)
    created_ids = [i.incident_id for i in response.results if i.action == "created"]
    assert created_ids and created_ids[0] is not None
    incident_id = created_ids[0]
    incident_service.resolve_incident(
        db, incident_id, IncidentActionIn(actor="kenny")
    )

    try:
        incident_service.acknowledge_incident(
            db, incident_id, IncidentActionIn(actor="kenny")
        )
    except Exception as exc:
        assert getattr(exc, "code", "") == "INCIDENT_ALREADY_RESOLVED"
    else:
        raise AssertionError("ack on resolved should 409")

    # New anomaly after resolve creates a fresh incident (fingerprint free).
    add_http_requests(
        db, service, ok=0, errors=25, start=BASE + timedelta(seconds=400)
    )
    response2 = DetectionRunRequest.model_validate(
        {
            "from": BASE + timedelta(seconds=300),
            "to": BASE + timedelta(seconds=700),
        }
    )
    out = detection.run_detection(db, response2)
    assert out.incidents_created >= 1


def test_auto_resolve_after_clear_runs(db, monkeypatch):
    from app.core import config as config_module
    from app.services import detection as detection_module

    service = make_service(db)
    add_http_requests(db, service, ok=17, errors=3)
    first = run(db)
    assert first.incidents_created >= 1

    # Force threshold to 2 clears for a fast test.
    settings = config_module.get_settings()
    monkeypatch.setattr(settings, "detection_auto_resolve_clears", 2)
    monkeypatch.setattr(
        detection_module, "get_settings", lambda: settings
    )

    # Two clear runs (normal traffic, no anomalies): sufficient sample but
    # no rule triggers. error_rate 0/20, latency low, no deploy.
    add_http_requests(
        db,
        service,
        ok=20,
        errors=0,
        start=BASE + timedelta(seconds=10_000),
    )
    cursor = BASE + timedelta(seconds=10_000)
    db.add_all(
        [
            MetricPoint(
                service_id=service.id,
                metric_name="http_request_duration_ms",
                value=100.0,
                unit="ms",
                recorded_at=cursor + timedelta(seconds=i),
                labels={"route": "/api/checkout"},
            )
            for i in range(20)
        ]
    )
    db.flush()
    clear = DetectionRunRequest.model_validate(
        {
            "from": BASE + timedelta(seconds=10_000),
            "to": BASE + timedelta(seconds=10_300),
        }
    )
    out1 = detection.run_detection(db, clear)
    out2 = detection.run_detection(db, clear)
    actions = [i.action for i in out2.results]
    assert "auto_resolved" in actions, actions

    remaining = db.scalar(
        select(func.count())
        .select_from(Incident)
        .where(Incident.status.not_in(["resolved", "closed"]))
    )
    assert remaining == 0
