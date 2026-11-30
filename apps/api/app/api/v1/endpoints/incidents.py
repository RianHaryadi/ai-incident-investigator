"""Incident list and detail endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.deps import enforce_operator_auth
from app.core.database import get_db
from app.schemas.enums import IncidentStatus, Severity
from app.schemas.health import ErrorResponse
from app.schemas.incidents import (
    IncidentActionIn,
    IncidentDetailOut,
    IncidentListResponse,
)
from app.schemas.validation import UtcDatetime
from app.services.incidents import acknowledge_incident, get_incident, list_incidents, resolve_incident

router = APIRouter(tags=["incidents"])


@router.get(
    "/incidents",
    response_model=IncidentListResponse,
    summary="List incidents with filters and pagination",
)
def get_incidents(
    status: IncidentStatus | None = None,
    severity: Severity | None = None,
    service_id: UUID | None = None,
    from_: UtcDatetime | None = Query(default=None, alias="from"),
    to: UtcDatetime | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> IncidentListResponse:
    return list_incidents(
        db,
        status=status,
        severity=severity,
        service_id=service_id,
        start=from_,
        end=to,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/incidents/{incident_id}",
    response_model=IncidentDetailOut,
    responses={404: {"model": ErrorResponse, "description": "Incident not found"}},
    summary="Incident detail with evidence count",
)
def get_incident_detail(
    incident_id: UUID,
    db: Session = Depends(get_db),
) -> IncidentDetailOut:
    return get_incident(db, incident_id)


@router.patch(
    "/incidents/{incident_id}/acknowledge",
    response_model=IncidentDetailOut,
    responses={
        401: {
            "model": ErrorResponse,
            "description": "X-Operator-Key is missing or invalid",
        },
        404: {"model": ErrorResponse, "description": "Incident not found"},
        409: {"model": ErrorResponse, "description": "Incident already resolved"},
        503: {"model": ErrorResponse, "description": "Operator key not configured"},
    },
    summary="Acknowledge an incident (open -> investigating)",
)
def acknowledge_incident_detail(
    incident_id: UUID,
    payload: IncidentActionIn | None = None,
    db: Session = Depends(get_db),
    actor: str = Depends(enforce_operator_auth),
) -> IncidentDetailOut:
    return acknowledge_incident(db, incident_id, payload or IncidentActionIn(), actor=actor)


@router.patch(
    "/incidents/{incident_id}/resolve",
    response_model=IncidentDetailOut,
    responses={
        401: {
            "model": ErrorResponse,
            "description": "X-Operator-Key is missing or invalid",
        },
        404: {"model": ErrorResponse, "description": "Incident not found"},
        409: {"model": ErrorResponse, "description": "Incident already resolved"},
        503: {"model": ErrorResponse, "description": "Operator key not configured"},
    },
    summary="Resolve an incident with an optional note",
)
def resolve_incident_detail(
    incident_id: UUID,
    payload: IncidentActionIn | None = None,
    db: Session = Depends(get_db),
    actor: str = Depends(enforce_operator_auth),
) -> IncidentDetailOut:
    return resolve_incident(db, incident_id, payload or IncidentActionIn(), actor=actor)
