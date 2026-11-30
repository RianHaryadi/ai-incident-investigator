"""Readiness probe must reflect real database availability and schema state."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.v1.endpoints import health as health_endpoint
from app.core.config import get_settings
from app.core.database import dispose_engine
from app.main import create_app


def test_ready_returns_200_when_database_is_up(client) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "database": "ok",
        "migrations": "current",
    }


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


def test_ready_returns_503_when_the_schema_is_behind_the_head_migration(
    client, monkeypatch
) -> None:
    monkeypatch.setattr(
        health_endpoint,
        "_current_migration_heads",
        lambda _connection: {"0000_stale_revision"},
    )

    response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "NOT_READY"
    # The message must stay generic: no revision ids, no table names.
    assert "0000_stale_revision" not in body["error"]["message"]


def test_ready_returns_503_when_the_migration_scripts_are_not_found(
    client, monkeypatch
) -> None:
    monkeypatch.setattr(
        get_settings(),
        "alembic_script_location",
        "/nonexistent/path/to/migrations",
    )

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "NOT_READY"


def test_migration_location_defaults_to_a_path_that_exists_locally() -> None:
    """The default must resolve without extra configuration on a dev box."""

    location = health_endpoint._migrations_directory()

    assert location.is_dir()
    assert (location / "versions").is_dir()


def test_migration_location_follows_the_settings_value(monkeypatch) -> None:
    monkeypatch.setattr(
        get_settings(),
        "alembic_script_location",
        "/nonexistent/path/to/migrations",
    )

    assert str(health_endpoint._migrations_directory()) == (
        "/nonexistent/path/to/migrations"
    )


def test_ready_returns_503_when_the_schema_is_empty(client, monkeypatch) -> None:
    monkeypatch.setattr(
        health_endpoint,
        "_current_migration_heads",
        lambda _connection: set(),
    )

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "NOT_READY"


def test_ready_error_message_does_not_leak_internal_details(
    client, monkeypatch
) -> None:
    monkeypatch.setattr(
        health_endpoint,
        "_current_migration_heads",
        lambda _connection: {"0000_stale_revision"},
    )

    response = client.get("/health/ready")
    message = response.json()["error"]["message"]

    assert "alembic" not in message.lower()
    assert "0000_stale_revision" not in message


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


def test_live_does_not_check_the_migration_state(client, monkeypatch) -> None:
    def _explode(_connection):
        raise AssertionError("live must not read the migration state")

    monkeypatch.setattr(health_endpoint, "_current_migration_heads", _explode)

    response = client.get("/health/live")

    assert response.status_code == 200
