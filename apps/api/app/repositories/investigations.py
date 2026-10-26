"""Database access for investigation runs (T5).

Only query/transaction helpers live here. Prompt construction, provider calls,
and validation belong to :mod:`app.services.investigation`.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    DeploymentEvent,
    HypothesisEvidence,
    Incident,
    IncidentEvidence,
    Investigation,
    InvestigationHypothesis,
    MetricPoint,
    Service,
    TelemetryEvent,
)
from app.schemas.enums import InvestigationStatus


def get_incident_service(
    session: Session, incident_id: UUID
) -> tuple[Incident, Service] | None:
    stmt = (
        select(Incident, Service)
        .join(Service, Incident.service_id == Service.id)
        .where(Incident.id == incident_id)
    )
    row = session.execute(stmt).first()
    return (row[0], row[1]) if row is not None else None


def list_evidence(
    session: Session, incident_id: UUID
) -> list[
    tuple[IncidentEvidence, TelemetryEvent | None, MetricPoint | None, DeploymentEvent | None]
]:
    stmt = (
        select(IncidentEvidence, TelemetryEvent, MetricPoint, DeploymentEvent)
        .outerjoin(
            TelemetryEvent, IncidentEvidence.telemetry_event_id == TelemetryEvent.id
        )
        .outerjoin(
            MetricPoint, IncidentEvidence.metric_point_id == MetricPoint.id
        )
        .outerjoin(
            DeploymentEvent,
            IncidentEvidence.deployment_event_id == DeploymentEvent.id,
        )
        .where(IncidentEvidence.incident_id == incident_id)
    )
    return list(session.execute(stmt).all())


def active_investigation(session: Session, incident_id: UUID) -> Investigation | None:
    stmt = (
        select(Investigation)
        .where(
            Investigation.incident_id == incident_id,
            Investigation.status.in_(
                [InvestigationStatus.QUEUED, InvestigationStatus.RUNNING]
            ),
        )
        .limit(1)
    )
    return session.scalar(stmt)


def create_investigation(
    session: Session,
    *,
    incident_id: UUID,
    provider: str,
    model: str,
    prompt_version: str,
) -> Investigation:
    investigation = Investigation(
        incident_id=incident_id,
        status=InvestigationStatus.QUEUED,
        provider=provider,
        model=model,
        prompt_version=prompt_version,
    )
    session.add(investigation)
    session.flush()
    return investigation


def get_investigation(
    session: Session, investigation_id: UUID
) -> tuple[Investigation, Incident, Service] | None:
    stmt = (
        select(Investigation, Incident, Service)
        .join(Incident, Investigation.incident_id == Incident.id)
        .join(Service, Incident.service_id == Service.id)
        .where(Investigation.id == investigation_id)
    )
    row = session.execute(stmt).first()
    return (row[0], row[1], row[2]) if row is not None else None


def list_investigations(
    session: Session, incident_id: UUID
) -> list[Investigation]:
    stmt = (
        select(Investigation)
        .where(Investigation.incident_id == incident_id)
        .order_by(Investigation.created_at.desc(), Investigation.id.desc())
    )
    return list(session.scalars(stmt))


def list_hypotheses(
    session: Session, investigation_id: UUID
) -> list[InvestigationHypothesis]:
    stmt = (
        select(InvestigationHypothesis)
        .where(InvestigationHypothesis.investigation_id == investigation_id)
        .order_by(InvestigationHypothesis.rank)
    )
    return list(session.scalars(stmt))


def list_relationships(
    session: Session, hypothesis_ids: list[UUID]
) -> list[HypothesisEvidence]:
    if not hypothesis_ids:
        return []
    stmt = select(HypothesisEvidence).where(
        HypothesisEvidence.hypothesis_id.in_(hypothesis_ids)
    )
    return list(session.scalars(stmt))
