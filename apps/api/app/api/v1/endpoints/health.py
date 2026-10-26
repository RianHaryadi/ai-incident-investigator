"""Health endpoints.

``/health/live`` must never touch the database: it only proves that the API
process can serve requests. ``/health/ready`` checks required dependencies.
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.database import get_engine
from app.core.logging import get_logger
from app.core.request_id import get_request_id
from app.schemas.health import ErrorResponse, HealthLive, HealthReady

router = APIRouter(tags=["health"])
logger = get_logger(__name__)


@router.get("/health/live", response_model=HealthLive)
def live() -> HealthLive:
    return HealthLive()


@router.get(
    "/health/ready",
    response_model=HealthReady,
    responses={503: {"model": ErrorResponse, "description": "A dependency is not ready"}},
)
def ready(request: Request):
    try:
        # Also covers an unusable DATABASE_URL: creating the engine or checking
        # out a connection fails before any query runs.
        engine = get_engine()
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        logger.warning("Readiness check failed: database unavailable", exc_info=True)
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "NOT_READY",
                    "message": "Database is not ready",
                    "request_id": get_request_id(request),
                }
            },
        )
    return HealthReady()
