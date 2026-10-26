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


class IncidentDetailOut(IncidentOut):
    fingerprint: str


class IncidentListResponse(BaseModel):
    items: list[IncidentOut]
    total: int
    limit: int
    offset: int
