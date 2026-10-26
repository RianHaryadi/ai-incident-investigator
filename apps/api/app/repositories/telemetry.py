"""Database access for telemetry and deployment rows."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import DeploymentEvent, MetricPoint, TelemetryEvent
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
