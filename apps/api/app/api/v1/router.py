"""Version 1 API router."""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    deployments,
    detection,
    incidents,
    investigations,
    services,
    telemetry,
)

api_router = APIRouter()
api_router.include_router(services.router)
api_router.include_router(telemetry.router)
api_router.include_router(deployments.router)
api_router.include_router(detection.router)
api_router.include_router(incidents.router)
api_router.include_router(investigations.router)
