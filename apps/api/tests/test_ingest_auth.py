"""Optional ingest API key (``INGEST_API_KEY``): default OFF, enforced when set.

The suite itself runs with no key configured (default), so every legacy test
keeps the original open behaviour. The "configured" cases below flip the
setting through ``monkeypatch`` instead of touching the environment.
"""

from __future__ import annotations

import pytest

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import DeploymentEvent, MetricPoint, TelemetryEvent
from tests.payloads import deployment, log_event, metric_point

# Placeholder value only; never a real credential.
TEST_KEY = "test-ingest-key-placeholder"


@pytest.fixture(autouse=True)
def _clear_ambient_ingest_key(monkeypatch):
    """Ignore any ambient INGEST_API_KEY so the tests own the contract."""

    monkeypatch.setattr(get_settings(), "ingest_api_key", None)
    yield


def _count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_suite_runs_with_ingest_auth_off_by_default(client) -> None:
    """Guard: ambient INGEST_API_KEY must not leak into the test run."""

    assert not get_settings().ingest_api_key


def test_ingest_without_header_works_when_no_key_is_configured(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/logs", json={"events": [log_event()]}
    )

    assert response.status_code == 200, response.text
    assert response.json()["accepted"] == 1
    db.rollback()
    assert _count(db, TelemetryEvent) == 1


def test_missing_header_is_rejected_when_key_is_configured(client, db, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "ingest_api_key", TEST_KEY)

    response = client.post(
        "/api/v1/telemetry/logs", json={"events": [log_event()]}
    )

    assert response.status_code == 401, response.text
    body = response.json()
    assert body["error"]["code"] == "INGEST_API_KEY_MISSING"
    assert body["error"]["message"]
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
    # Rejected before any write.
    db.rollback()
    assert _count(db, TelemetryEvent) == 0


def test_wrong_key_is_rejected_when_key_is_configured(client, db, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "ingest_api_key", TEST_KEY)

    response = client.post(
        "/api/v1/telemetry/logs",
        json={"events": [log_event()]},
        headers={"X-Ingest-Key": "definitely-wrong"},
    )

    assert response.status_code == 401, response.text
    assert response.json()["error"]["code"] == "INGEST_API_KEY_INVALID"
    db.rollback()
    assert _count(db, TelemetryEvent) == 0


def test_correct_key_is_accepted(client, db, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "ingest_api_key", TEST_KEY)

    response = client.post(
        "/api/v1/telemetry/logs",
        json={"events": [log_event()]},
        headers={"X-Ingest-Key": TEST_KEY},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 1, "rejected": 0, "errors": []}
    db.rollback()
    assert _count(db, TelemetryEvent) == 1


def test_empty_key_keeps_legacy_open_behaviour(client, monkeypatch) -> None:
    """An empty value means OFF, exactly like an unset variable."""

    monkeypatch.setattr(get_settings(), "ingest_api_key", "")

    response = client.post(
        "/api/v1/telemetry/logs", json={"events": [log_event()]}
    )

    assert response.status_code == 200, response.text
    assert response.json()["accepted"] == 1


def test_metrics_and_deployments_ingest_are_protected(client, db, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "ingest_api_key", TEST_KEY)

    no_header = [
        client.post("/api/v1/telemetry/metrics", json={"points": [metric_point()]}),
        client.post("/api/v1/deployments", json=deployment()),
    ]
    assert [response.status_code for response in no_header] == [401, 401]
    assert [response.json()["error"]["code"] for response in no_header] == [
        "INGEST_API_KEY_MISSING",
        "INGEST_API_KEY_MISSING",
    ]

    with_key = [
        client.post(
            "/api/v1/telemetry/metrics",
            json={"points": [metric_point()]},
            headers={"X-Ingest-Key": TEST_KEY},
        ),
        client.post(
            "/api/v1/deployments",
            json=deployment(),
            headers={"X-Ingest-Key": TEST_KEY},
        ),
    ]
    assert [response.status_code for response in with_key] == [200, 201]

    db.rollback()
    assert _count(db, MetricPoint) == 1
    assert _count(db, DeploymentEvent) == 1
    assert _count(db, TelemetryEvent) == 0


def test_read_endpoints_stay_open_when_key_is_configured(client, monkeypatch) -> None:
    """Reads follow the repository default (no auth); only ingest is gated."""

    monkeypatch.setattr(get_settings(), "ingest_api_key", TEST_KEY)

    logs = client.get("/api/v1/telemetry/logs")
    metrics = client.get("/api/v1/telemetry/metrics")

    assert logs.status_code == 200, logs.text
    assert metrics.status_code == 200, metrics.text
    assert logs.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}


def test_openapi_documents_the_ingest_header(client) -> None:
    schema = client.get("/openapi.json").json()

    for path in (
        "/api/v1/telemetry/logs",
        "/api/v1/telemetry/metrics",
        "/api/v1/deployments",
    ):
        parameters = schema["paths"][path]["post"].get("parameters", [])
        names = {parameter["name"] for parameter in parameters}
        assert "X-Ingest-Key" in names, f"{path} does not document X-Ingest-Key"
