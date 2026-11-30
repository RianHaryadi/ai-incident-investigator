"""Telemetry ingestion endpoints (logs and metrics) and read-only queries."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.deps import enforce_ingest_auth, enforce_ingest_payload_limit
from app.core.database import get_db
from app.schemas.enums import Severity
from app.schemas.health import ErrorResponse
from app.schemas.telemetry import (
    IngestResult,
    LogIngestBatch,
    LogQueryResponse,
    MetricIngestBatch,
    MetricQueryResponse,
)
from app.schemas.validation import EnvironmentName, ServiceName, TraceId, UtcDatetime
from app.services.telemetry import (
    ingest_logs,
    ingest_metrics,
    query_logs,
    query_metrics,
)

router = APIRouter(tags=["telemetry"])

INGEST_RESPONSES = {
    401: {
        "model": ErrorResponse,
        "description": "INGEST_API_KEY is configured and the X-Ingest-Key "
        "header is missing or invalid",
    },
    413: {"model": ErrorResponse, "description": "Request body exceeds the size limit"},
    422: {
        "model": ErrorResponse,
        "description": "Invalid envelope, batch too large, or every item was rejected",
    },
    503: {"model": ErrorResponse, "description": "Database unavailable"},
}

QUERY_RESPONSES = {
    422: {"model": ErrorResponse, "description": "Invalid query parameters"},
    503: {"model": ErrorResponse, "description": "Database unavailable"},
}


@router.post(
    "/telemetry/logs",
    response_model=IngestResult,
    responses=INGEST_RESPONSES,
    summary="Ingest a batch of application log events",
)
def post_logs(
    payload: LogIngestBatch,
    db: Session = Depends(get_db),
    _: None = Depends(enforce_ingest_auth),
    __: None = Depends(enforce_ingest_payload_limit),
) -> IngestResult:
    return ingest_logs(db, payload.events)


@router.post(
    "/telemetry/metrics",
    response_model=IngestResult,
    responses=INGEST_RESPONSES,
    summary="Ingest a batch of metric points",
)
def post_metrics(
    payload: MetricIngestBatch,
    db: Session = Depends(get_db),
    _: None = Depends(enforce_ingest_auth),
    __: None = Depends(enforce_ingest_payload_limit),
) -> IngestResult:
    return ingest_metrics(db, payload.points)


@router.get(
    "/telemetry/logs",
    response_model=LogQueryResponse,
    responses=QUERY_RESPONSES,
    summary="Query stored log events (read-only analytics)",
    description=(
        "Filter stored log events by service, environment, severity, trace id "
        "and time range. Ordered by `occurred_at` descending then `id` "
        "descending for stable pagination. No free-text search: this is "
        "incident analytics, not a log index."
    ),
)
def get_logs(
    service_name: ServiceName | None = None,
    environment: EnvironmentName | None = None,
    severity: Severity | None = None,
    trace_id: TraceId | None = None,
    from_: UtcDatetime | None = Query(default=None, alias="from"),
    to: UtcDatetime | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> LogQueryResponse:
    return query_logs(
        db,
        service_name=service_name,
        environment=environment,
        severity=severity,
        trace_id=trace_id,
        start=from_,
        end=to,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/telemetry/metrics",
    response_model=MetricQueryResponse,
    responses=QUERY_RESPONSES,
    summary="Query stored metric points (read-only analytics)",
    description=(
        "Filter stored metric points by service, environment, metric name and "
        "time range. Ordered by `recorded_at` descending then `id` descending "
        "for stable pagination. Aggregations (rate, p95) are intentionally "
        "left to the caller."
    ),
)
def get_metrics(
    service_name: ServiceName | None = None,
    environment: EnvironmentName | None = None,
    metric_name: str | None = Query(default=None, min_length=1, max_length=200),
    from_: UtcDatetime | None = Query(default=None, alias="from"),
    to: UtcDatetime | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> MetricQueryResponse:
    return query_metrics(
        db,
        service_name=service_name,
        environment=environment,
        metric_name=metric_name,
        start=from_,
        end=to,
        limit=limit,
        offset=offset,
    )
