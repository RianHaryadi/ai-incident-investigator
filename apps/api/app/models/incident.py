"""Incident lifecycle and incident evidence links."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import CreatedAtMixin, UUIDPrimaryKeyMixin, enum_type
from app.schemas.enums import IncidentStatus, Severity


class Incident(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint(
            "resolved_at IS NULL OR resolved_at >= started_at",
            name="ck_incidents_resolved_after_started",
        ),
        CheckConstraint(
            "occurrence_count >= 1",
            name="ck_incidents_occurrence_count_positive",
        ),
        Index("ix_incidents_fingerprint", "fingerprint"),
        # An incident is identified by (service, environment, rule) via the
        # fingerprint. At most one active (not resolved/closed) incident may
        # exist for a fingerprint; resolved incidents are kept as history.
        Index(
            "uq_incidents_active_fingerprint",
            "fingerprint",
            unique=True,
            postgresql_where=text("status NOT IN ('resolved', 'closed')"),
        ),
    )

    service_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("services.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    severity: Mapped[Severity] = mapped_column(
        enum_type(Severity, "incident_severity"), nullable=False
    )
    status: Mapped[IncidentStatus] = mapped_column(
        enum_type(IncidentStatus, "incident_status"),
        nullable=False,
        server_default=IncidentStatus.OPEN.value,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    acknowledged_by: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resolved_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Ticket reference produced by the ticket provider (see
    # app.providers.tickets). Both stay NULL until a provider returns them.
    ticket_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ticket_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    consecutive_clear_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    # Detection metadata (T3): rule that raised the incident, how many times a
    # newer anomalous event was observed, and the newest anomaly timestamp.
    rule_id: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=text("'unknown'")
    )
    occurrence_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    last_detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Used by T3 to deduplicate active incidents for the same service/rule.
    fingerprint: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class IncidentEvidence(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "incident_evidence"
    __table_args__ = (
        CheckConstraint(
            "(telemetry_event_id IS NOT NULL)::int"
            " + (metric_point_id IS NOT NULL)::int"
            " + (deployment_event_id IS NOT NULL)::int = 1",
            name="ck_incident_evidence_exactly_one_source",
        ),
        # One evidence row per source record per incident. PostgreSQL treats
        # NULLs as distinct in a plain UNIQUE constraint, so the uniqueness is
        # expressed as partial indexes on the non-null source column.
        Index(
            "uq_incident_evidence_telemetry_event",
            "incident_id",
            "telemetry_event_id",
            unique=True,
            postgresql_where=text("telemetry_event_id IS NOT NULL"),
        ),
        Index(
            "uq_incident_evidence_metric_point",
            "incident_id",
            "metric_point_id",
            unique=True,
            postgresql_where=text("metric_point_id IS NOT NULL"),
        ),
        Index(
            "uq_incident_evidence_deployment_event",
            "incident_id",
            "deployment_event_id",
            unique=True,
            postgresql_where=text("deployment_event_id IS NOT NULL"),
        ),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    telemetry_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("telemetry_events.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    metric_point_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("metric_points.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    deployment_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("deployment_events.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    relevance_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
