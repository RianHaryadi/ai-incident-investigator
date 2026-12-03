"""Incident read contracts (T3)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.enums import IncidentStatus, Severity


class IncidentServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    environment: str


class IncidentOut(BaseModel):
    id: UUID
    title: str
    severity: Severity
    status: IncidentStatus
    service: IncidentServiceOut
    rule_id: str
    started_at: datetime
    resolved_at: datetime | None
    last_detected_at: datetime
    occurrence_count: int
    evidence_count: int
    created_at: datetime
    updated_at: datetime
    # Ticket reference (optional): set when a ticket provider created one.
    ticket_id: str | None = None
    ticket_url: str | None = None


class IncidentDetailOut(IncidentOut):
    fingerprint: str


class IncidentListResponse(BaseModel):
    items: list[IncidentOut]
    total: int
    limit: int
    offset: int


class IncidentActionIn(BaseModel):
    """Actor + optional note for acknowledge/resolve. No auth yet."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    actor: str = "operator"
    note: str | None = None
