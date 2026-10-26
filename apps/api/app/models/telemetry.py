"""Telemetry tables: application events (logs) and metric points."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import CreatedAtMixin, UUIDPrimaryKeyMixin, enum_type
from app.schemas.enums import Severity


class TelemetryEvent(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "telemetry_events"
    __table_args__ = (
        CheckConstraint(
            "octet_length(message) <= 8192",
            name="ck_telemetry_events_message_length",
        ),
        Index("ix_telemetry_events_service_occurred_at", "service_id", "occurred_at"),
        Index("ix_telemetry_events_trace_id", "trace_id"),
    )

    service_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("services.id", ondelete="CASCADE"),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(
        String(50), nullable=False, server_default=text("'log'")
    )
    severity: Mapped[Severity] = mapped_column(
        enum_type(Severity, "telemetry_severity"), nullable=False
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class MetricPoint(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "metric_points"
    __table_args__ = (
        Index(
            "ix_metric_points_service_metric_recorded_at",
            "service_id",
            "metric_name",
            "recorded_at",
        ),
    )

    service_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("services.id", ondelete="CASCADE"),
        nullable=False,
    )
    metric_name: Mapped[str] = mapped_column(String(200), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(50), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    labels: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
