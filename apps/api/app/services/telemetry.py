"""Telemetry ingestion business logic.

The HTTP layer only parses and shapes responses. This module validates each
batched item individually (partial accept), resolves services safely, and
persists all accepted rows in a single transaction.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.logging import get_logger
from app.models import DeploymentEvent, Service
from app.repositories.services import get_or_create

from app.repositories.telemetry import (
    add_deployment_event,
    add_metric_point,
    add_telemetry_event,
    list_log_events,
    list_metric_points,
)
from app.schemas.enums import Severity
from app.schemas.telemetry import (
    DeploymentIn,
    IngestErrorItem,
    IngestResult,
    LogEventIn,
    LogEventOut,
    LogQueryResponse,
    MetricPointIn,
    MetricPointOut,
    MetricQueryResponse,
)

logger = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)


def _validation_reason(exc: ValidationError) -> str:
    """Turn the first Pydantic error into a short, safe reason string."""

    error = exc.errors()[0] if exc.errors() else {}
    location = ".".join(str(part) for part in error.get("loc", ()))
    message = str(error.get("msg", "Invalid value"))
    # Pydantic prefixes value-error messages; keep the human-readable part.
    if message.startswith("Value error, "):
        message = message[len("Value error, ") :]
    return f"{location}: {message}" if location else message


def _check_batch_size(count: int) -> None:
    maximum = get_settings().telemetry_batch_max
    if count > maximum:
        raise ApiError(
            "BATCH_TOO_LARGE",
            f"Batch contains {count} items; the maximum is {maximum}",
            status_code=422,
        )


def _validate_items(
    raw_items: list[Any],
    schema: type[T],
    *,
    item_label: str,
) -> tuple[list[tuple[int, T]], list[IngestErrorItem]]:
    if not raw_items:
        raise ApiError(
            "EMPTY_BATCH",
            f"At least one {item_label} is required",
            status_code=422,
        )
    _check_batch_size(len(raw_items))

    valid: list[tuple[int, T]] = []
    errors: list[IngestErrorItem] = []
    for index, raw in enumerate(raw_items):
        try:
            valid.append((index, schema.model_validate(raw)))
        except ValidationError as exc:
            errors.append(IngestErrorItem(index=index, reason=_validation_reason(exc)))
    return valid, errors


def _all_rejected(count: int, errors: list[IngestErrorItem], item_label: str) -> ApiError:
    first_reason = errors[0].reason if errors else "invalid payload"
    return ApiError(
        "ALL_ITEMS_REJECTED",
        f"All {count} {item_label} were rejected; first error: {first_reason}",
        status_code=422,
    )


def _service_for(
    session: Session,
    cache: dict[tuple[str, str], Service],
    name: str,
    environment: str,
) -> Service:
    key = (name, environment)
    service = cache.get(key)
    if service is None:
        service = get_or_create(session, name=name, environment=environment)
        cache[key] = service
    return service


def _commit(session: Session, what: str) -> None:
    try:
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        logger.exception("Failed to persist %s", what)
        raise ApiError(
            "DATABASE_ERROR",
            f"Could not persist {what}",
            status_code=503,
        ) from None


def ingest_logs(session: Session, raw_events: list[Any]) -> IngestResult:
    valid, errors = _validate_items(raw_events, LogEventIn, item_label="events")
    if not valid:
        raise _all_rejected(len(raw_events), errors, "events")

    cache: dict[tuple[str, str], Service] = {}
    try:
        for _, event in valid:
            service = _service_for(
                session, cache, event.service_name, event.environment
            )
            add_telemetry_event(
                session,
                service_id=service.id,
                severity=event.severity,
                message=event.message,
                occurred_at=event.occurred_at,
                trace_id=event.trace_id,
                attributes=event.attributes,
            )
    except SQLAlchemyError:
        session.rollback()
        logger.exception("Failed to resolve services for log ingestion")
        raise ApiError(
            "DATABASE_ERROR", "Could not persist telemetry", status_code=503
        ) from None

    _commit(session, "telemetry events")
    return IngestResult(accepted=len(valid), rejected=len(errors), errors=errors)


def ingest_metrics(session: Session, raw_points: list[Any]) -> IngestResult:
    valid, errors = _validate_items(raw_points, MetricPointIn, item_label="points")
    if not valid:
        raise _all_rejected(len(raw_points), errors, "points")

    cache: dict[tuple[str, str], Service] = {}
    try:
        for _, point in valid:
            service = _service_for(
                session, cache, point.service_name, point.environment
            )
            add_metric_point(
                session,
                service_id=service.id,
                metric_name=point.metric_name,
                value=point.value,
                unit=point.unit,
                recorded_at=point.recorded_at,
                labels=point.labels,
            )
    except SQLAlchemyError:
        session.rollback()
        logger.exception("Failed to resolve services for metric ingestion")
        raise ApiError(
            "DATABASE_ERROR", "Could not persist metric points", status_code=503
        ) from None

    _commit(session, "metric points")
    return IngestResult(accepted=len(valid), rejected=len(errors), errors=errors)


def record_deployment(session: Session, payload: DeploymentIn) -> DeploymentEvent:
    try:
        service = get_or_create(
            session, name=payload.service_name, environment=payload.environment
        )
        deployment = add_deployment_event(
            session,
            service_id=service.id,
            version=payload.version,
            environment=payload.environment,
            deployed_at=payload.deployed_at,
            metadata=payload.metadata,
        )
    except SQLAlchemyError:
        session.rollback()
        logger.exception("Failed to persist deployment event")
        raise ApiError(
            "DATABASE_ERROR", "Could not persist deployment", status_code=503
        ) from None

    _commit(session, "deployment event")
    return deployment


# --- read-only analytics queries -------------------------------------------


def _check_time_range(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None and start > end:
        raise ApiError(
            "TELEMETRY_INVALID_TIME_RANGE",
            "'from' must be earlier than or equal to 'to'",
            status_code=422,
        )


def query_logs(
    session: Session,
    *,
    service_name: str | None,
    environment: str | None,
    severity: Severity | None,
    trace_id: str | None,
    start: datetime | None,
    end: datetime | None,
    limit: int,
    offset: int,
) -> LogQueryResponse:
    """Filter + paginate stored log events (no free-text search)."""

    _check_time_range(start, end)
    rows, total = list_log_events(
        session,
        service_name=service_name,
        environment=environment,
        severity=severity,
        trace_id=trace_id,
        start=start,
        end=end,
        limit=limit,
        offset=offset,
    )
    items = [
        LogEventOut(
            id=event.id,
            service_name=service.name,
            environment=service.environment,
            severity=event.severity,
            message=event.message,
            trace_id=event.trace_id,
            occurred_at=event.occurred_at,
            attributes=event.attributes,
        )
        for event, service in rows
    ]
    return LogQueryResponse(items=items, total=total, limit=limit, offset=offset)


def query_metrics(
    session: Session,
    *,
    service_name: str | None,
    environment: str | None,
    metric_name: str | None,
    start: datetime | None,
    end: datetime | None,
    limit: int,
    offset: int,
) -> MetricQueryResponse:
    """Filter + paginate stored metric points (no free-text search)."""

    _check_time_range(start, end)
    rows, total = list_metric_points(
        session,
        service_name=service_name,
        environment=environment,
        metric_name=metric_name,
        start=start,
        end=end,
        limit=limit,
        offset=offset,
    )
    items = [
        MetricPointOut(
            id=point.id,
            service_name=service.name,
            environment=service.environment,
            metric_name=point.metric_name,
            value=point.value,
            unit=point.unit,
            recorded_at=point.recorded_at,
            labels=point.labels,
        )
        for point, service in rows
    ]
    return MetricQueryResponse(
        items=items, total=total, limit=limit, offset=offset
    )
