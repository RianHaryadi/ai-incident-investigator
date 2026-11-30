"""Detection trigger endpoint."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from app.api.v1.deps import enforce_operator_auth
from app.core.config import get_settings
from app.core.database import get_db
from app.schemas.detection import DetectionRunRequest, DetectionRunResponse
from app.schemas.health import ErrorResponse
from app.services.detection import run_detection
from app.services.investigation import create_investigation, execute_investigation

router = APIRouter(tags=["detection"])


@router.post(
    "/detection/run",
    response_model=DetectionRunResponse,
    responses={
        401: {
            "model": ErrorResponse,
            "description": "X-Operator-Key is missing or invalid",
        },
        422: {"model": ErrorResponse, "description": "Invalid detection window"},
        503: {"model": ErrorResponse, "description": "Operator key or database unavailable"},
    },
    summary="Run deterministic detection rules over a UTC window",
)
def post_detection_run(
    background_tasks: BackgroundTasks,
    payload: DetectionRunRequest | None = None,
    db: Session = Depends(get_db),
    _actor: str = Depends(enforce_operator_auth),
) -> DetectionRunResponse:
    response = run_detection(db, payload)

    # Unattended path: queue an investigation for every incident this run
    # *created*. Updates of an existing incident are skipped — re-running the
    # LLM on every scheduler tick would be wasteful and noisy.
    if get_settings().investigation_auto_trigger:
        for item in response.results:
            if item.action != "created" or item.incident_id is None:
                continue
            try:
                created = create_investigation(db, item.incident_id)
            except Exception:  # noqa: BLE001 - never fail detection
                db.rollback()
                continue
            background_tasks.add_task(execute_investigation, created.id)

    return response
