"""Shared pytest fixtures for the API test suite.

These tests intentionally run against a real PostgreSQL instance: schema
constraints (CHECK, FK ON DELETE), JSONB and ``timestamptz`` behaviour cannot
be verified on SQLite. Inside Docker Compose ``DATABASE_URL`` points at the
``db`` service, so ``docker compose run --rm api pytest`` works out of the box.

Test isolation is achieved by truncating all domain tables before every test.
The schema itself is created exactly once per session by running
``alembic upgrade head`` against an empty ``public`` schema.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import dispose_engine, get_engine, get_session_factory
from app.main import create_app

API_ROOT = Path(__file__).resolve().parents[1]

TABLES = (
    "hypothesis_evidence",
    "investigation_hypotheses",
    "investigations",
    "incident_evidence",
    "incidents",
    "deployment_events",
    "metric_points",
    "telemetry_events",
    "services",
)


def alembic_config() -> Config:
    """Alembic config pointing at the same database as the application."""

    config = Config(str(API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", get_settings().database_url)
    return config


def _require_postgres() -> None:
    url = get_settings().database_url
    if not url.startswith("postgresql"):
        raise RuntimeError(
            "T2 integration tests require PostgreSQL; set DATABASE_URL to a "
            f"postgresql+psycopg URL (got {url!r})"
        )


def reset_schema() -> None:
    """Drop and recreate ``public`` so the next migration starts from zero."""

    dispose_engine()
    engine = get_engine()
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    dispose_engine()


def truncate_all_tables() -> None:
    dispose_engine()
    engine = get_engine()
    with engine.begin() as connection:
        connection.execute(
            text(f"TRUNCATE TABLE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        )


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    """Create the schema from an empty database via Alembic."""

    _require_postgres()
    reset_schema()
    command.upgrade(alembic_config(), "head")
    yield
    dispose_engine()


@pytest.fixture(autouse=True)
def clean_tables(migrated_database: None) -> Iterator[None]:
    truncate_all_tables()
    yield


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def db() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def database_url() -> str:
    """Exposed for tests that assert against the configured database."""

    return os.environ.get("DATABASE_URL") or get_settings().database_url
