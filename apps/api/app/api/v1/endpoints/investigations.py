"""Investigation submission, history, and detail endpoints (T5)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.orm import Session

from app.api.v1.deps import enforce_operator_auth
from app.core.database import get_db
from app.schemas.health import ErrorResponse
from app.schemas.investigation import (
    InvestigationCreateOut,
    InvestigationDetailOut,
    InvestigationListResponse,
)
from app.services.investigation import (
    create_investigation,
    execute_investigation,
    get_investigation_detail,
    list_incident_investigations,
)

router = APIRouter(tags=["investigations"])

_NOT_FOUND = {"model": ErrorResponse, "description": "Incident not found"}
_IN_PROGRESS = {
    "model": ErrorResponse,
    "description": "An investigation is already queued or running",
}


@router.post(
    "/incidents/{incident_id}/investigations",
    response_model=InvestigationCreateOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        401: {
            "model": ErrorResponse,
            "description": "X-Operator-Key is missing or invalid",
        },
        404: _NOT_FOUND,
        409: _IN_PROGRESS,
        503: {"model": ErrorResponse, "description": "Operator key not configured"},
    },
    summary="Queue an investigation for an incident",
)
def start_investigation(
    incident_id: UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _actor: str = Depends(enforce_operator_auth),
) -> InvestigationCreateOut:
    created = create_investigation(db, incident_id)
    # The request session is closed after the response; the background task
    # opens its own session inside execute_investigation.
    background_tasks.add_task(execute_investigation, created.id)
    return created


@router.get(
    "/incidents/{incident_id}/investigations",
    response_model=InvestigationListResponse,
    responses={404: _NOT_FOUND},
    summary="Investigation history for an incident (newest first)",
)
def get_incident_investigations(
    incident_id: UUID,
    db: Session = Depends(get_db),
) -> InvestigationListResponse:
    return list_incident_investigations(db, incident_id)


@router.get(
    "/investigations/{investigation_id}",
    response_model=InvestigationDetailOut,
    responses={
        404: {"model": ErrorResponse, "description": "Investigation not found"}
    },
    summary="Investigation detail with validated hypotheses and evidence",
)
def get_investigation(
    investigation_id: UUID,
    db: Session = Depends(get_db),
) -> InvestigationDetailOut:
    return get_investigation_detail(db, investigation_id)
