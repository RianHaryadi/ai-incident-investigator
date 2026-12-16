from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
import httpx
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.deps import enforce_operator_auth
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import ApiError
from app.models import MetricPoint, Service
from app.schemas.validation import EnvironmentName, ServiceName
from app.services.telemetry import ingest_metrics
from app.smoke.probe import METRIC_FAILED, metric_points, probe_check
from app.smoke.registry import (
    SmokeRegistryError,
    SmokeService,
    load_registry,
    tier_interval_seconds,
)

router = APIRouter(prefix="/smoke", tags=["smoke"])


class SmokeCheckStatus(BaseModel):
    name: str
    path: str
    passed: bool | None
    status_code: int | None
    duration_ms: int | None
    reason: str | None
    checked_at: datetime | None


class SmokeServiceStatus(BaseModel):
    name: str
    environment: str
    interval_seconds: int
    checks: list[SmokeCheckStatus]


class SmokeRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_name: ServiceName
    environment: EnvironmentName


def _registry():
    try:
        return load_registry(get_settings().smoke_registry_path)
    except SmokeRegistryError:
        raise ApiError("SMOKE_NOT_CONFIGURED", "Monitoring registry is unavailable", status_code=503) from None


def _status(service: SmokeService, db: Session) -> SmokeServiceStatus:
    stale_at = datetime.now(timezone.utc) - timedelta(
        seconds=2 * tier_interval_seconds(service.tier, get_settings())
    )
    checks = []
    for check in service.checks:
        point = db.scalar(
            select(MetricPoint)
            .join(Service, Service.id == MetricPoint.service_id)
            .where(
                Service.name == service.name,
                Service.environment == service.environment,
                MetricPoint.metric_name == METRIC_FAILED,
                MetricPoint.labels["check"].astext == check.name,
                MetricPoint.value.in_([0, 1]),
            )
            .order_by(MetricPoint.recorded_at.desc(), MetricPoint.id.desc())
            .limit(1)
        )
        fresh = point is not None and point.recorded_at >= stale_at
        labels = point.labels if point else {}
        status = str(labels.get("status_code", ""))
        duration = str(labels.get("duration_ms", ""))
        checks.append(SmokeCheckStatus(
            name=check.name,
            path=check.path,
            passed=(point.value == 0) if fresh else None,
            status_code=int(status) if status.isdecimal() and len(status) <= 3 else None,
            duration_ms=int(duration) if duration.isdecimal() and len(duration) <= 9 else None,
            reason=(labels.get("reason") or None) if fresh else "no_recent_observation",
            checked_at=point.recorded_at if point else None,
        ))
    return SmokeServiceStatus(name=service.name, environment=service.environment,
                              interval_seconds=tier_interval_seconds(service.tier, get_settings()), checks=checks)


@router.get("/status", response_model=list[SmokeServiceStatus])
def get_smoke_status(db: Session = Depends(get_db)) -> list[SmokeServiceStatus]:
    return [_status(service, db) for service in _registry().services]


@router.post("/run", response_model=SmokeServiceStatus)
def run_smoke(
    payload: SmokeRunRequest,
    db: Session = Depends(get_db),
    _actor: str = Depends(enforce_operator_auth),
) -> SmokeServiceStatus:
    service = _registry().find(payload.service_name, payload.environment)
    if service is None:
        raise ApiError("SERVICE_NOT_FOUND", "Service is not registered for monitoring", status_code=404)
    # ponytail: one attempt for manual checks; periodic runner handles retries.
    with httpx.Client() as client:
        results = [probe_check(client, service=service, check=check, retries=0) for check in service.checks]
    ingest_metrics(db, metric_points(results))
    return _status(service, db)
