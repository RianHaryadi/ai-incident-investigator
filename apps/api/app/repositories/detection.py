"""Database access for the deterministic detection engine (T3).

Only query/transaction concerns live here; threshold decisions are in
``app.services.detection``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Sequence
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import (
    DeploymentEvent,
    Incident,
    IncidentEvidence,
    MetricPoint,
    Service,
    TelemetryEvent,
)
from app.schemas.enums import IncidentStatus, Severity


def list_services(
    session: Session,
    *,
    service_name: str | None = None,
    environment: str | None = None,
) -> list[Service]:
    stmt = select(Service)
    if service_name is not None:
        stmt = stmt.where(Service.name == service_name)
    if environment is not None:
        stmt = stmt.where(Service.environment == environment)
    stmt = stmt.order_by(Service.name, Service.environment)
    return list(session.scalars(stmt))


def metric_points(
    session: Session,
    *,
    service_id: UUID,
    metric_names: Sequence[str],
    start: datetime,
    end: datetime,
) -> list[MetricPoint]:
    stmt = (
        select(MetricPoint)
        .where(
            MetricPoint.service_id == service_id,
            MetricPoint.metric_name.in_(list(metric_names)),
            MetricPoint.recorded_at >= start,
            MetricPoint.recorded_at <= end,
        )
        .order_by(MetricPoint.recorded_at, MetricPoint.id)
    )
    return list(session.scalars(stmt))


def error_logs(
    session: Session,
    *,
    service_id: UUID,
    start: datetime,
    end: datetime,
    error_type: str,
) -> list[TelemetryEvent]:
    """Error/critical logs plus any log carrying the configured error_type."""

    stmt = (
        select(TelemetryEvent)
        .where(
            TelemetryEvent.service_id == service_id,
            TelemetryEvent.occurred_at >= start,
            TelemetryEvent.occurred_at <= end,
            or_(
                TelemetryEvent.severity.in_([Severity.ERROR, Severity.CRITICAL]),
                TelemetryEvent.attributes["error_type"].astext == error_type,
            ),
        )
        .order_by(TelemetryEvent.occurred_at, TelemetryEvent.id)
    )
    return list(session.scalars(stmt))


def timeout_logs(
    session: Session,
    *,
    service_id: UUID,
    start: datetime,
    end: datetime,
    error_type: str,
) -> list[TelemetryEvent]:
    stmt = (
        select(TelemetryEvent)
        .where(
            TelemetryEvent.service_id == service_id,
            TelemetryEvent.occurred_at >= start,
            TelemetryEvent.occurred_at <= end,
            TelemetryEvent.attributes["error_type"].astext == error_type,
        )
        .order_by(TelemetryEvent.occurred_at, TelemetryEvent.id)
    )
    return list(session.scalars(stmt))


def deployments_before(
    session: Session,
    *,
    service_id: UUID,
    environment: str,
    started_at: datetime,
    earliest: datetime,
    limit: int,
) -> list[DeploymentEvent]:
    stmt = (
        select(DeploymentEvent)
        .where(
            DeploymentEvent.service_id == service_id,
            DeploymentEvent.environment == environment,
            DeploymentEvent.deployed_at >= earliest,
            DeploymentEvent.deployed_at <= started_at,
        )
        .order_by(DeploymentEvent.deployed_at.desc(), DeploymentEvent.id)
        .limit(limit)
    )
    return list(session.scalars(stmt))


def active_incident_for_update(
    session: Session, fingerprint: str
) -> Incident | None:
    stmt = (
        select(Incident)
        .where(
            Incident.fingerprint == fingerprint,
            Incident.status.not_in(
                [IncidentStatus.RESOLVED, IncidentStatus.CLOSED]
            ),
        )
        .with_for_update()
    )
    return session.scalar(stmt)


def get_incident(
    session: Session, incident_id: UUID
) -> tuple[Incident, Service, int] | None:
    evidence_count = (
        select(func.count(IncidentEvidence.id))
        .where(IncidentEvidence.incident_id == Incident.id)
        .correlate(Incident)
        .scalar_subquery()
    )
    stmt = (
        select(Incident, Service, evidence_count)
        .join(Service, Incident.service_id == Service.id)
        .where(Incident.id == incident_id)
    )
    row = session.execute(stmt).first()
    return (row[0], row[1], int(row[2] or 0)) if row is not None else None


def list_incidents(
    session: Session,
    *,
    status: IncidentStatus | None = None,
    severity: Severity | None = None,
    service_id: UUID | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int,
    offset: int,
) -> tuple[list[tuple[Incident, Service, int]], int]:
    filters = []
    if status is not None:
        filters.append(Incident.status == status)
    if severity is not None:
        filters.append(Incident.severity == severity)
    if service_id is not None:
        filters.append(Incident.service_id == service_id)
    if start is not None:
        filters.append(Incident.started_at >= start)
    if end is not None:
        filters.append(Incident.started_at <= end)

    total = (
        session.scalar(select(func.count()).select_from(Incident).where(*filters))
        or 0
    )

    evidence_count = (
        select(func.count(IncidentEvidence.id))
        .where(IncidentEvidence.incident_id == Incident.id)
        .correlate(Incident)
        .scalar_subquery()
    )
    stmt = (
        select(Incident, Service, evidence_count)
        .join(Service, Incident.service_id == Service.id)
        .where(*filters)
        .order_by(Incident.started_at.desc(), Incident.id)
        .limit(limit)
        .offset(offset)
    )
    rows = session.execute(stmt).all()
    return [(row[0], row[1], int(row[2] or 0)) for row in rows], int(total)


def evidence_count(
    session: Session,
    *,
    incident_id: UUID,
    telemetry_event: bool = False,
    metric_point: bool = False,
    deployment_event: bool = False,
) -> int:
    """Count linked evidence of one source kind for an incident."""

    if metric_point:
        column = IncidentEvidence.metric_point_id
    elif telemetry_event:
        column = IncidentEvidence.telemetry_event_id
    elif deployment_event:
        column = IncidentEvidence.deployment_event_id
    else:  # pragma: no cover - guarded by callers
        raise ValueError("one evidence kind is required")

    return (
        session.scalar(
            select(func.count())
            .select_from(IncidentEvidence)
            .where(
                IncidentEvidence.incident_id == incident_id,
                column.is_not(None),
            )
        )
        or 0
    )


def _insert_evidence(
    session: Session,
    *,
    incident_id: UUID,
    relevance_reason: str,
    telemetry_event_id: UUID | None = None,
    metric_point_id: UUID | None = None,
    deployment_event_id: UUID | None = None,
) -> bool:
    stmt = (
        pg_insert(IncidentEvidence)
        .values(
            id=uuid4(),
            incident_id=incident_id,
            telemetry_event_id=telemetry_event_id,
            metric_point_id=metric_point_id,
            deployment_event_id=deployment_event_id,
            relevance_reason=relevance_reason,
        )
        .on_conflict_do_nothing()
        # ``CursorResult.rowcount`` is -1 for INSERT ... ON CONFLICT under
        # psycopg/SQLAlchemy here, so a rowcount check would always report
        # "not inserted". RETURNING gives an unambiguous answer: one row when
        # the evidence was inserted, no row when the conflict target matched.
        .returning(IncidentEvidence.id)
    )
    return session.execute(stmt).scalar_one_or_none() is not None


def add_metric_evidence(
    session: Session,
    *,
    incident_id: UUID,
    metric_point_id: UUID,
    relevance_reason: str,
) -> bool:
    return _insert_evidence(
        session,
        incident_id=incident_id,
        metric_point_id=metric_point_id,
        relevance_reason=relevance_reason,
    )


def add_log_evidence(
    session: Session,
    *,
    incident_id: UUID,
    telemetry_event_id: UUID,
    relevance_reason: str,
) -> bool:
    return _insert_evidence(
        session,
        incident_id=incident_id,
        telemetry_event_id=telemetry_event_id,
        relevance_reason=relevance_reason,
    )


def add_deployment_evidence(
    session: Session,
    *,
    incident_id: UUID,
    deployment_event_id: UUID,
    relevance_reason: str,
) -> bool:
    return _insert_evidence(
        session,
        incident_id=incident_id,
        deployment_event_id=deployment_event_id,
        relevance_reason=relevance_reason,
    )
