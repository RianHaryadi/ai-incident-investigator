"""Incident read use-cases."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import Incident, Service
from app.repositories import detection as repository
from app.schemas.enums import IncidentStatus, Severity
from app.schemas.incidents import (
    IncidentDetailOut,
    IncidentListResponse,
    IncidentOut,
    IncidentServiceOut,
)


def _to_out(incident: Incident, service: Service, evidence_count: int) -> IncidentOut:
    return IncidentOut(
        id=incident.id,
        title=incident.title,
        severity=incident.severity,
        status=incident.status,
        service=IncidentServiceOut(
            name=service.name, environment=service.environment
        ),
        rule_id=incident.rule_id,
        started_at=incident.started_at,
        resolved_at=incident.resolved_at,
        last_detected_at=incident.last_detected_at,
        occurrence_count=incident.occurrence_count,
        evidence_count=evidence_count,
        created_at=incident.created_at,
        updated_at=incident.updated_at,
    )


def list_incidents(
    session: Session,
    *,
    status: IncidentStatus | None,
    severity: Severity | None,
    service_id: UUID | None,
    start: datetime | None,
    end: datetime | None,
    limit: int,
    offset: int,
) -> IncidentListResponse:
    rows, total = repository.list_incidents(
        session,
        status=status,
        severity=severity,
        service_id=service_id,
        start=start,
        end=end,
        limit=limit,
        offset=offset,
    )
    return IncidentListResponse(
        items=[_to_out(incident, service, count) for incident, service, count in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_incident(session: Session, incident_id: UUID) -> IncidentDetailOut:
    row = repository.get_incident(session, incident_id)
    if row is None:
        raise ApiError("INCIDENT_NOT_FOUND", "Incident not found", status_code=404)
    incident, service, evidence_count = row
    base = _to_out(incident, service, evidence_count)
    return IncidentDetailOut(
        **base.model_dump(),
        fingerprint=incident.fingerprint,
    )
