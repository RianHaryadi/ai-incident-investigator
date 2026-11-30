"""Database access for telemetry and deployment rows."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import DeploymentEvent, MetricPoint, Service, TelemetryEvent
from app.schemas.enums import Severity


def add_telemetry_event(
    session: Session,
    *,
    service_id: UUID,
    severity: Severity,
    message: str,
    occurred_at: datetime,
    trace_id: str | None,
    attributes: dict[str, Any],
) -> TelemetryEvent:
    event = TelemetryEvent(
        service_id=service_id,
        event_type="log",
        severity=severity,
        message=message,
        trace_id=trace_id,
        occurred_at=occurred_at,
        attributes=attributes,
    )
    session.add(event)
    return event


def add_metric_point(
    session: Session,
    *,
    service_id: UUID,
    metric_name: str,
    value: float,
    unit: str,
    recorded_at: datetime,
    labels: dict[str, Any],
) -> MetricPoint:
    point = MetricPoint(
        service_id=service_id,
        metric_name=metric_name,
        value=value,
        unit=unit,
        recorded_at=recorded_at,
        labels=labels,
    )
    session.add(point)
    return point


def add_deployment_event(
    session: Session,
    *,
    service_id: UUID,
    version: str,
    environment: str,
    deployed_at: datetime,
    metadata: dict[str, Any],
) -> DeploymentEvent:
    deployment = DeploymentEvent(
        service_id=service_id,
        version=version,
        environment=environment,
        deployed_at=deployed_at,
        metadata_=metadata,
    )
    session.add(deployment)
    return deployment


# --- read-only analytics queries -------------------------------------------


def list_log_events(
    session: Session,
    *,
    service_name: str | None = None,
    environment: str | None = None,
    severity: Severity | None = None,
    trace_id: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[tuple[TelemetryEvent, Service]], int]:
    """Filterable, deterministically ordered log page plus its total count.

    Ordering is ``occurred_at DESC, id DESC`` so pagination never reshuffles
    rows that share a timestamp. No free-text search is performed on purpose:
    this is incident analytics, not a log index.
    """

    conditions = []
    if service_name is not None:
        conditions.append(Service.name == service_name)
    if environment is not None:
        conditions.append(Service.environment == environment)
    if severity is not None:
        conditions.append(TelemetryEvent.severity == severity)
    if trace_id is not None:
        conditions.append(TelemetryEvent.trace_id == trace_id)
    if start is not None:
        conditions.append(TelemetryEvent.occurred_at >= start)
    if end is not None:
        conditions.append(TelemetryEvent.occurred_at <= end)

    joins = (TelemetryEvent.service_id == Service.id,)
    total = (
        session.scalar(
            select(func.count())
            .select_from(TelemetryEvent)
            .join(Service, *joins)
            .where(*conditions)
        )
        or 0
    )
    stmt = (
        select(TelemetryEvent, Service)
        .join(Service, *joins)
        .where(*conditions)
        .order_by(TelemetryEvent.occurred_at.desc(), TelemetryEvent.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.execute(stmt).all()), total


def list_metric_points(
    session: Session,
    *,
    service_name: str | None = None,
    environment: str | None = None,
    metric_name: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[tuple[MetricPoint, Service]], int]:
    """Filterable, deterministically ordered metric page plus its total count.

    Ordering is ``recorded_at DESC, id DESC`` (same contract as log queries).
    """

    conditions = []
    if service_name is not None:
        conditions.append(Service.name == service_name)
    if environment is not None:
        conditions.append(Service.environment == environment)
    if metric_name is not None:
        conditions.append(MetricPoint.metric_name == metric_name)
    if start is not None:
        conditions.append(MetricPoint.recorded_at >= start)
    if end is not None:
        conditions.append(MetricPoint.recorded_at <= end)

    joins = (MetricPoint.service_id == Service.id,)
    total = (
        session.scalar(
            select(func.count())
            .select_from(MetricPoint)
            .join(Service, *joins)
            .where(*conditions)
        )
        or 0
    )
    stmt = (
        select(MetricPoint, Service)
        .join(Service, *joins)
        .where(*conditions)
        .order_by(MetricPoint.recorded_at.desc(), MetricPoint.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.execute(stmt).all()), total
