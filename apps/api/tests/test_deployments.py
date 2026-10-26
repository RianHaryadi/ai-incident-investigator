"""Deployment event endpoint tests."""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import DeploymentEvent, Service
from tests.payloads import deployment


def test_record_deployment_returns_201_and_persists(client, db) -> None:
    response = client.post("/api/v1/deployments", json=deployment())

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["version"] == "1.4.2"
    assert body["environment"] == "test"
    assert body["metadata"] == {"commit": "abc123", "actor": "ci"}
    assert body["service_id"]

    db.rollback()
    row = db.scalars(select(DeploymentEvent)).one()
    assert row.metadata_ == {"commit": "abc123", "actor": "ci"}
    assert row.deployed_at.utcoffset().total_seconds() == 0


def test_naive_deployed_at_is_rejected(client, db) -> None:
    response = client.post(
        "/api/v1/deployments",
        json=deployment(deployed_at="2026-10-23T01:20:00"),
    )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "timezone-aware" in body["error"]["message"]
    db.rollback()
    assert db.scalar(select(func.count()).select_from(DeploymentEvent)) == 0


def test_deployments_do_not_duplicate_service(client, db) -> None:
    first = client.post("/api/v1/deployments", json=deployment())
    second = client.post(
        "/api/v1/deployments", json=deployment(version="1.4.3")
    )
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["service_id"] == second.json()["service_id"]

    db.rollback()
    assert db.scalar(select(func.count()).select_from(Service)) == 1
    assert db.scalar(select(func.count()).select_from(DeploymentEvent)) == 2


def test_blank_version_is_rejected(client) -> None:
    response = client.post("/api/v1/deployments", json=deployment(version="   "))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_deployment_metadata_must_be_object(client) -> None:
    response = client.post(
        "/api/v1/deployments", json=deployment(metadata=["not", "an", "object"])
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_deployment_payload_over_limit_returns_413(client, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "telemetry_max_batch_bytes", 128)
    response = client.post(
        "/api/v1/deployments",
        json=deployment(metadata={"blob": "x" * 400}),
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
