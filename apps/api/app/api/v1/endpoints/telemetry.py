"""Telemetry ingestion endpoints (logs and metrics)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.v1.deps import enforce_ingest_payload_limit
from app.core.database import get_db
from app.schemas.health import ErrorResponse
from app.schemas.telemetry import (
    IngestResult,
    LogIngestBatch,
    MetricIngestBatch,
)
from app.services.telemetry import ingest_logs, ingest_metrics

router = APIRouter(tags=["telemetry"])

INGEST_RESPONSES = {
    413: {"model": ErrorResponse, "description": "Request body exceeds the size limit"},
    422: {
        "model": ErrorResponse,
        "description": "Invalid envelope, batch too large, or every item was rejected",
    },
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
    _: None = Depends(enforce_ingest_payload_limit),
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
    _: None = Depends(enforce_ingest_payload_limit),
) -> IngestResult:
    return ingest_metrics(db, payload.points)
