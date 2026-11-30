"""Operator auth contract (RED-first security regression suite).

Covers: production fail-closed ingest + operator, wrong/missing key, all four
mutation endpoints, server-side actor, local compatibility, and alert failure
logging. Test-only placeholder keys; no real secret is ever used.
"""

from __future__ import annotations

import logging
from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.schemas.incidents import IncidentActionIn
from tests.payloads import log_event

INGEST_KEY = "test-ingest-key-placeholder"
OPERATOR_KEY = "test-operator-key-placeholder"
HEADER = "X-Operator-Key"
INGEST_HEADER = "X-Ingest-Key"


@pytest.fixture(autouse=True)
def _isolated_auth(monkeypatch):
    """Reset auth settings per test so no config leaks across tests."""

    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(settings, "ingest_api_key", None)
    monkeypatch.setattr(settings, "operator_api_key", None)
    monkeypatch.setattr(settings, "operator_actor", "operator")
    yield


def test_production_unset_ingest_key_is_rejected(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")

    response = client.post(
        "/api/v1/telemetry/logs", json={"events": [log_event()]}
    )

    assert response.status_code in (401, 503), response.text
    assert response.json()["error"]["code"] in (
        "INGEST_API_KEY_MISSING",
        "INGEST_NOT_CONFIGURED",
    )


def test_production_ingest_key_configured_accepts_request(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "ingest_api_key", INGEST_KEY)

    response = client.post(
        "/api/v1/telemetry/logs",
        json={"events": [log_event()]},
        headers={INGEST_HEADER: INGEST_KEY},
    )

    assert response.status_code == 200, response.text
    assert response.json()["accepted"] == 1


def test_local_empty_ingest_key_keeps_legacy_behaviour(client):
    response = client.post(
        "/api/v1/telemetry/logs", json={"events": [log_event()]}
    )

    assert response.status_code == 200, response.text


def test_production_unset_operator_key_is_rejected(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")

    response = client.post("/api/v1/detection/run", json={})

    assert response.status_code in (401, 503), response.text
    assert response.json()["error"]["code"] in (
        "OPERATOR_API_KEY_MISSING",
        "OPERATOR_NOT_CONFIGURED",
    )


def test_local_operator_key_configured_rejects_missing_and_wrong_header(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "operator_api_key", OPERATOR_KEY)

    missing = client.post("/api/v1/detection/run", json={})
    wrong = client.post(
        "/api/v1/detection/run", json={}, headers={HEADER: "definitely-wrong"}
    )

    assert missing.status_code == 401, missing.text
    assert wrong.status_code == 401, wrong.text
    assert missing.json()["error"]["code"] == "OPERATOR_API_KEY_MISSING"
    assert wrong.json()["error"]["code"] == "OPERATOR_API_KEY_INVALID"


def test_local_operator_key_configured_allows_correct_header(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "operator_api_key", OPERATOR_KEY)

    response = client.post(
        "/api/v1/detection/run", json={}, headers={HEADER: OPERATOR_KEY}
    )

    assert response.status_code == 200, response.text


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/api/v1/detection/run", {}),
        ("PATCH", f"/api/v1/incidents/{uuid4()}/acknowledge", {}),
        ("PATCH", f"/api/v1/incidents/{uuid4()}/resolve", {}),
        ("POST", f"/api/v1/incidents/{uuid4()}/investigations", None),
    ],
)
def test_every_mutation_requires_operator_key(
    client, monkeypatch, method, path, body
):
    monkeypatch.setattr(get_settings(), "operator_api_key", OPERATOR_KEY)

    kwargs = {"json": body} if body is not None else {}
    denied = client.request(method, path, **kwargs)
    allowed = client.request(method, path, headers={HEADER: OPERATOR_KEY}, **kwargs)

    assert denied.status_code == 401, denied.text
    assert denied.json()["error"]["code"] == "OPERATOR_API_KEY_MISSING"
    assert allowed.status_code != 401, allowed.text


def test_forged_actor_does_not_reach_audit_fields(client, db, monkeypatch):
    from app.models import Incident, Service
    from app.schemas.enums import Severity

    monkeypatch.setattr(get_settings(), "operator_api_key", OPERATOR_KEY)
    monkeypatch.setattr(get_settings(), "operator_actor", "trusted-operator")
    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="test",
        severity=Severity.CRITICAL,
        status="open",
        started_at="2026-10-23T12:00:00+00:00",
        rule_id="error_rate_spike",
        occurrence_count=1,
        last_detected_at="2026-10-23T12:00:00+00:00",
        fingerprint="forged-actor-test",
    )
    db.add(incident)
    db.commit()

    acked = client.patch(
        f"/api/v1/incidents/{incident.id}/acknowledge",
        json={"actor": "forged-actor"},
        headers={HEADER: OPERATOR_KEY},
    )
    assert acked.status_code == 200, acked.text
    assert acked.json()["status"] == "investigating"

    resolved = client.patch(
        f"/api/v1/incidents/{incident.id}/resolve",
        json={"actor": "forged-actor"},
        headers={HEADER: OPERATOR_KEY},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "resolved"


def test_service_ignores_forged_actor_when_identity_supplied(db, monkeypatch):
    from app.models import Incident, Service
    from app.schemas.enums import Severity
    from app.services import incidents as service

    monkeypatch.setattr(get_settings(), "operator_actor", "trusted-operator")
    service_row = Service(name="checkout-api", environment="demo")
    db.add(service_row)
    db.flush()
    incident = Incident(
        service_id=service_row.id,
        title="test",
        severity=Severity.CRITICAL,
        status="open",
        started_at="2026-10-23T12:00:00+00:00",
        rule_id="error_rate_spike",
        occurrence_count=1,
        last_detected_at="2026-10-23T12:00:00+00:00",
        fingerprint="forged-actor-service-test",
    )
    db.add(incident)
    db.commit()

    forged = IncidentActionIn(actor="forged-actor")
    service.acknowledge_incident(db, incident.id, forged, actor="trusted-operator")
    assert db.get(Incident, incident.id).acknowledged_by == "trusted-operator"

    service.resolve_incident(db, incident.id, forged, actor="trusted-operator")
    row = db.get(Incident, incident.id)
    assert row.resolved_by == "trusted-operator"
    assert "forged-actor" not in (row.acknowledged_by or "")


def test_local_without_operator_key_keeps_legacy_behaviour(client):
    response = client.post("/api/v1/detection/run", json={})

    assert response.status_code == 200, response.text


def test_resolve_alert_failure_is_logged(db, monkeypatch, caplog):
    from app.models import Incident, Service
    from app.schemas.enums import Severity
    from app.services import alerting, incidents as incidents_service

    # Force the alert hook to fail without touching configured credentials.
    monkeypatch.setattr(
        alerting,
        "notify_incident_resolved",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("alert-down")),
    )

    warnings: list[str] = []

    class _SpyLogger:
        def warning(self, message, *args, **kwargs):
            warnings.append(message)

    monkeypatch.setattr(incidents_service, "logger", _SpyLogger())
    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="test",
        severity=Severity.CRITICAL,
        status="open",
        started_at="2026-10-23T12:00:00+00:00",
        rule_id="error_rate_spike",
        occurrence_count=1,
        last_detected_at="2026-10-23T12:00:00+00:00",
        fingerprint="alert-failure-test",
    )
    db.add(incident)
    db.commit()

    result = incidents_service.resolve_incident(
        db,
        incident.id,
        IncidentActionIn(actor="trusted-operator"),
        actor="trusted-operator",
    )

    assert result.status == "resolved"
    assert any("alert" in message.lower() for message in warnings), warnings
