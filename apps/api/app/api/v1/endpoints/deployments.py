"""Deployment event endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.v1.deps import enforce_ingest_auth, enforce_ingest_payload_limit
from app.core.database import get_db
from app.schemas.health import ErrorResponse
from app.schemas.telemetry import DeploymentIn, DeploymentOut
from app.services.telemetry import record_deployment

router = APIRouter(tags=["deployments"])


@router.post(
    "/deployments",
    response_model=DeploymentOut,
    status_code=201,
    responses={
        401: {
            "model": ErrorResponse,
            "description": "INGEST_API_KEY is configured and the X-Ingest-Key "
            "header is missing or invalid",
        },
        413: {
            "model": ErrorResponse,
            "description": "Request body exceeds the size limit",
        },
        422: {"model": ErrorResponse, "description": "Invalid deployment payload"},
        503: {"model": ErrorResponse, "description": "Database unavailable"},
    },
    summary="Record a deployment event",
)
def post_deployment(
    payload: DeploymentIn,
    db: Session = Depends(get_db),
    _: None = Depends(enforce_ingest_auth),
    __: None = Depends(enforce_ingest_payload_limit),
) -> DeploymentOut:
    deployment = record_deployment(db, payload)
    return DeploymentOut.model_validate(deployment)
