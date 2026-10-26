"""Investigation runs, hypotheses, and their evidence references."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import CreatedAtMixin, UUIDPrimaryKeyMixin, enum_type
from app.schemas.enums import InvestigationStatus


class Investigation(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "investigations"
    __table_args__ = (
        # Only one investigation may be in flight for an incident. Completed
        # and failed runs are retained as history and may be rerun freely.
        Index(
            "uq_investigations_active_incident",
            "incident_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[InvestigationStatus] = mapped_column(
        enum_type(InvestigationStatus, "investigation_status"),
        nullable=False,
        server_default=InvestigationStatus.QUEUED.value,
    )
    provider: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    conclusion: Mapped[str | None] = mapped_column(Text, nullable=True)
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    requires_human_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )


class InvestigationHypothesis(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "investigation_hypotheses"
    __table_args__ = (
        UniqueConstraint(
            "investigation_id", "rank", name="uq_investigation_hypotheses_rank"
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_investigation_hypotheses_confidence_range",
        ),
        Index("ix_investigation_hypotheses_investigation_id", "investigation_id"),
    )

    investigation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    cause: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_checks: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )


class HypothesisEvidence(Base):
    """Join table between a hypothesis and an ``incident_evidence`` row.

    The composite primary key enforces uniqueness of
    ``(hypothesis_id, evidence_id)`` while keeping the table free of a surrogate
    key.
    """

    __tablename__ = "hypothesis_evidence"
    __table_args__ = (
        CheckConstraint(
            "relationship IN ('supporting', 'contradicting')",
            name="ck_hypothesis_evidence_relationship",
        ),
        Index("ix_hypothesis_evidence_evidence_id", "evidence_id"),
    )

    hypothesis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("investigation_hypotheses.id", ondelete="CASCADE"),
        primary_key=True,
    )
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("incident_evidence.id", ondelete="CASCADE"),
        primary_key=True,
    )
    relationship: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'supporting'")
    )
