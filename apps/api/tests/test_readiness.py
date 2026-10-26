"""Readiness probe must reflect real database availability."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import dispose_engine
from app.main import create_app


def test_ready_returns_200_when_database_is_up(client) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok"}


def test_ready_returns_503_when_database_url_is_unusable(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql+psycopg://incident:devpassword@127.0.0.1:1/incident_db",
    )
    dispose_engine()

    try:
        with TestClient(create_app()) as client:
            response = client.get("/health/ready")
    finally:
        # Drop the engine built from the invalid URL; the fixture restores the
        # real DATABASE_URL before the next test.
        dispose_engine()

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "NOT_READY"
    assert body["error"]["message"]
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]


def test_live_does_not_require_database(monkeypatch) -> None:
    monkeypatch.setattr(
        get_settings(),
        "database_url",
        "postgresql+psycopg://incident:devpassword@127.0.0.1:1/incident_db",
    )
    dispose_engine()
    try:
        with TestClient(create_app()) as client:
            response = client.get("/health/live")
    finally:
        dispose_engine()

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
