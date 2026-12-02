"""Incident read + lifecycle use-cases."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.logging import get_logger
from app.models import Incident, Service
from app.repositories import detection as repository
from app.schemas.enums import IncidentStatus, Severity
from app.schemas.incidents import (
    IncidentActionIn,
    IncidentDetailOut,
    IncidentListResponse,
    IncidentOut,
    IncidentServiceOut,
)

logger = get_logger(__name__)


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
        ticket_id=incident.ticket_id,
        ticket_url=incident.ticket_url,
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


def acknowledge_incident(
    session: Session,
    incident_id: UUID,
    payload: IncidentActionIn,
    *,
    actor: str | None = None,
) -> IncidentDetailOut:
    row = repository.get_incident(session, incident_id)
    if row is None:
        raise ApiError("INCIDENT_NOT_FOUND", "Incident not found", status_code=404)
    incident, service, _ = row
    if incident.status in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED):
        raise ApiError(
            "INCIDENT_ALREADY_RESOLVED",
            f"Incident is already {incident.status.value}",
            status_code=409,
        )
    now = datetime.now(timezone.utc)
    incident.status = IncidentStatus.INVESTIGATING
    # Actor comes from the operator credential, never from the request body.
    incident.acknowledged_by = (actor or payload.actor)[:200]
    incident.acknowledged_at = now
    incident.consecutive_clear_count = 0
    session.commit()
    return get_incident(session, incident_id)


def resolve_incident(
    session: Session,
    incident_id: UUID,
    payload: IncidentActionIn,
    *,
    actor: str | None = None,
    resolved_by: str | None = None,
) -> IncidentDetailOut:
    row = repository.get_incident(session, incident_id)
    if row is None:
        raise ApiError("INCIDENT_NOT_FOUND", "Incident not found", status_code=404)
    incident, service, _ = row
    if incident.status in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED):
        raise ApiError(
            "INCIDENT_ALREADY_RESOLVED",
            f"Incident is already {incident.status.value}",
            status_code=409,
        )
    now = datetime.now(timezone.utc)
    actor = (actor or resolved_by or payload.actor)[:200]
    incident.status = IncidentStatus.RESOLVED
    incident.resolved_at = now
    incident.resolved_by = actor
    incident.resolution_note = (payload.note or "")[:2000] or None
    incident.consecutive_clear_count = 0
    session.commit()
    detail = get_incident(session, incident_id)
    try:
        from app.core.config import get_settings
        from app.services import alerting as alerting_service

        settings = get_settings()
        alerting_service.notify_incident_resolved(
            settings,
            title=incident.title,
            severity=incident.severity.value,
            service=service.name,
            environment=service.environment,
            incident_id=incident.id,
            resolved_by=actor,
        )
    except Exception:
        logger.warning("Resolve alert hook failed", exc_info=True)
    return detail
