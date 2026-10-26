"""Log ingestion: partial accept, validation limits, and persistence."""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import Service, TelemetryEvent
from tests.payloads import log_event


def _log_count(db) -> int:
    return db.scalar(select(func.count()).select_from(TelemetryEvent)) or 0


def test_ingest_valid_logs_accepted_and_persisted(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/logs",
        json={
            "events": [
                log_event(message="Database connection timeout"),
                log_event(
                    service_name="payments-api",
                    message="Upstream 503",
                    trace_id=None,
                ),
            ]
        },
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 2, "rejected": 0, "errors": []}

    db.rollback()
    events = db.scalars(select(TelemetryEvent).order_by(TelemetryEvent.message)).all()
    assert len(events) == 2
    persisted = {event.message: event for event in events}
    timeout = persisted["Database connection timeout"]
    assert timeout.severity.value == "error"
    assert timeout.trace_id == "trace-001"
    assert timeout.attributes == {
        "route": "/api/checkout",
        "error_type": "ConnectionTimeout",
    }
    assert timeout.occurred_at.tzinfo is not None
    assert timeout.occurred_at.utcoffset().total_seconds() == 0

    services = db.scalars(select(Service).order_by(Service.name)).all()
    assert [(service.name, service.environment) for service in services] == [
        ("checkout-api", "test"),
        ("payments-api", "test"),
    ]


def test_service_created_once_across_two_batches(client, db) -> None:
    for _ in range(2):
        response = client.post(
            "/api/v1/telemetry/logs", json={"events": [log_event()]}
        )
        assert response.status_code == 200, response.text

    db.rollback()
    service_count = db.scalar(select(func.count()).select_from(Service))
    assert service_count == 1
    assert _log_count(db) == 2


def test_partial_accept_keeps_valid_event(client, db) -> None:
    """One valid plus one invalid event: only the valid one is stored."""

    response = client.post(
        "/api/v1/telemetry/logs",
        json={
            "events": [
                log_event(message="valid event"),
                log_event(message="invalid severity event", severity="bogus"),
            ]
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["accepted"] == 1
    assert body["rejected"] == 1
    assert body["errors"][0]["index"] == 1
    assert "severity" in body["errors"][0]["reason"]

    db.rollback()
    messages = db.scalars(select(TelemetryEvent.message)).all()
    assert messages == ["valid event"]


def test_severity_is_case_insensitive_and_normalised(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/logs",
        json={"events": [log_event(severity="ERROR", message="uppercase severity")]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["accepted"] == 1

    db.rollback()
    event = db.scalars(select(TelemetryEvent)).one()
    assert event.severity.value == "error"


def test_naive_timestamp_is_rejected_with_clear_reason(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/logs",
        json={
            "events": [
                log_event(message="aware"),
                log_event(message="naive", occurred_at="2026-10-23T01:32:00"),
            ]
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["accepted"] == 1
    assert body["rejected"] == 1
    assert body["errors"][0]["index"] == 1
    assert "timezone-aware" in body["errors"][0]["reason"]

    db.rollback()
    assert db.scalars(select(TelemetryEvent.message)).all() == ["aware"]


def test_all_events_invalid_returns_documented_4xx_envelope(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/logs",
        json={"events": [log_event(severity="nope"), log_event(severity="higher")]},
    )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "ALL_ITEMS_REJECTED"
    assert body["error"]["message"]
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
    db.rollback()
    assert _log_count(db) == 0


def test_batch_over_configured_limit_is_rejected(client, db, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "telemetry_batch_max", 2)

    response = client.post(
        "/api/v1/telemetry/logs",
        json={"events": [log_event() for _ in range(3)]},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "BATCH_TOO_LARGE"
    db.rollback()
    assert _log_count(db) == 0


def test_oversized_payload_returns_413(client, db, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "telemetry_max_batch_bytes", 200)

    response = client.post(
        "/api/v1/telemetry/logs",
        json={"events": [log_event(message="x" * 400)]},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
    db.rollback()
    assert _log_count(db) == 0


def test_oversized_message_is_rejected_per_event(client, db, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "telemetry_message_max_bytes", 64)

    response = client.post(
        "/api/v1/telemetry/logs",
        json={
            "events": [
                log_event(message="short"),
                log_event(message="x" * 65),
            ]
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["accepted"] == 1
    assert body["rejected"] == 1
    assert "message" in body["errors"][0]["reason"]

    db.rollback()
    assert _log_count(db) == 1


def test_attributes_must_be_a_json_object(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/logs",
        json={
            "events": [
                log_event(message="ok"),
                log_event(message="bad attributes", attributes=["not", "an", "object"]),
            ]
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["accepted"], body["rejected"]) == (1, 1)
    assert "attributes" in body["errors"][0]["reason"]


def test_attributes_size_limit_is_enforced(client, db, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "telemetry_attributes_max_bytes", 64)

    response = client.post(
        "/api/v1/telemetry/logs",
        json={
            "events": [
                log_event(message="small attributes", attributes={"route": "/x"}),
                log_event(message="big attributes", attributes={"blob": "y" * 100}),
            ]
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["accepted"], body["rejected"]) == (1, 1)
    assert "attributes" in body["errors"][0]["reason"]


def test_empty_batch_is_rejected(client) -> None:
    response = client.post("/api/v1/telemetry/logs", json={"events": []})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
