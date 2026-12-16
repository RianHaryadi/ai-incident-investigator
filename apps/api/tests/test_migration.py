"""Migration tests: the schema must be reproducible from an empty database."""

from __future__ import annotations

from datetime import datetime, timezone

from alembic import command
from sqlalchemy import inspect, text

from app.core.database import dispose_engine, get_engine
from tests.conftest import alembic_config, reset_schema

DOMAIN_TABLES = {
    "dashboard_sessions",
    "services",
    "telemetry_events",
    "metric_points",
    "deployment_events",
    "incidents",
    "incident_evidence",
    "investigations",
    "investigation_hypotheses",
    "hypothesis_evidence",
}


def test_migration_created_full_schema_from_empty_database(migrated_database: None) -> None:
    """The session fixture dropped ``public`` and ran ``alembic upgrade head``."""

    engine = get_engine()
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    assert DOMAIN_TABLES <= tables
    assert "alembic_version" in tables

    with engine.connect() as connection:
        revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
    assert revision == "0006_dashboard_sessions"


def test_migration_indexes_and_constraints_exist(migrated_database: None) -> None:
    engine = get_engine()
    inspector = inspect(engine)

    indexes = {
        table: {index["name"] for index in inspector.get_indexes(table)}
        for table in (
            "telemetry_events",
            "metric_points",
            "incidents",
            "deployment_events",
            "incident_evidence",
        )
    }
    assert "ix_telemetry_events_service_occurred_at" in indexes["telemetry_events"]
    assert "ix_telemetry_events_trace_id" in indexes["telemetry_events"]
    assert (
        "ix_metric_points_service_metric_recorded_at" in indexes["metric_points"]
    )
    assert "ix_incidents_fingerprint" in indexes["incidents"]
    assert "uq_incidents_active_fingerprint" in indexes["incidents"]
    assert "uq_incident_evidence_metric_point" in indexes["incident_evidence"]
    assert "uq_incident_evidence_telemetry_event" in indexes["incident_evidence"]
    assert (
        "uq_incident_evidence_deployment_event" in indexes["incident_evidence"]
    )

    assert {
        "rule_id",
        "occurrence_count",
        "last_detected_at",
        "acknowledged_by",
        "acknowledged_at",
        "resolved_by",
        "resolution_note",
        "consecutive_clear_count",
        "ticket_id",
        "ticket_url",
    } <= {column["name"] for column in inspector.get_columns("incidents")}
    assert "ix_incidents_ticket_id" in indexes["incidents"]
    assert "ix_deployment_events_service_deployed_at" in indexes["deployment_events"]
    assert "ix_incident_evidence_incident_id" in indexes["incident_evidence"]

    evidence_checks = {
        constraint["name"]
        for constraint in inspector.get_check_constraints("incident_evidence")
    }
    assert "ck_incident_evidence_exactly_one_source" in evidence_checks

    assert {
        "latency_ms",
        "error_code",
        "requires_human_review",
    } <= {column["name"] for column in inspector.get_columns("investigations")}
    investigation_indexes = {
        index["name"] for index in inspector.get_indexes("investigations")
    }
    assert "uq_investigations_active_incident" in investigation_indexes

    services_uniques = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("services")
    }
    assert "uq_services_name_environment" in services_uniques


def test_ticket_reference_columns_round_trip(db) -> None:
    """The ticket columns are writable and readable on the incident row."""

    from app.models import Incident, Service
    from app.schemas.enums import IncidentStatus, Severity

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status=IncidentStatus.OPEN,
        started_at=datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc),
        rule_id="smoke_check_failed",
        occurrence_count=1,
        last_detected_at=datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc),
        fingerprint="fingerprint-1",
        ticket_id="TICKET-1",
        ticket_url="https://tickets.example/TICKET-1",
    )
    db.add(incident)
    db.commit()

    stored = db.get(Incident, incident.id)
    assert stored.ticket_id == "TICKET-1"
    assert stored.ticket_url == "https://tickets.example/TICKET-1"


def test_downgrade_base_then_upgrade_head_from_empty(migrated_database: None) -> None:
    """Round-trip proves the migration is not dependent on leftover state."""

    dispose_engine()
    command.downgrade(alembic_config(), "base")
    dispose_engine()

    inspector = inspect(get_engine())
    remaining = set(inspector.get_table_names())
    assert DOMAIN_TABLES.isdisjoint(remaining)

    # Rebuild the same schema the other tests rely on.
    reset_schema()
    command.upgrade(alembic_config(), "head")
    dispose_engine()

    inspector = inspect(get_engine())
    assert DOMAIN_TABLES <= set(inspector.get_table_names())
