"""Version 1 API router."""

from fastapi import APIRouter, Depends

from app.api.v1.endpoints.auth import enforce_dashboard_access

from app.api.v1.endpoints import (
    deployments,
    detection,
    incidents,
    investigations,
    services,
    smoke,
    telemetry,
)

api_router = APIRouter(dependencies=[Depends(enforce_dashboard_access)])
api_router.include_router(services.router)
api_router.include_router(smoke.router)
api_router.include_router(telemetry.router)
api_router.include_router(deployments.router)
api_router.include_router(detection.router)
api_router.include_router(incidents.router)
api_router.include_router(investigations.router)
