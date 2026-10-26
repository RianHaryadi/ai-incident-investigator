"""Detection trigger endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.detection import DetectionRunRequest, DetectionRunResponse
from app.schemas.health import ErrorResponse
from app.services.detection import run_detection

router = APIRouter(tags=["detection"])


@router.post(
    "/detection/run",
    response_model=DetectionRunResponse,
    responses={
        422: {"model": ErrorResponse, "description": "Invalid detection window"},
        503: {"model": ErrorResponse, "description": "Database unavailable"},
    },
    summary="Run deterministic detection rules over a UTC window",
)
def post_detection_run(
    payload: DetectionRunRequest | None = None,
    db: Session = Depends(get_db),
) -> DetectionRunResponse:
    return run_detection(db, payload)
