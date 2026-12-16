"""FastAPI application factory.

Importing this module must not open database connections; the engine is lazy.
"""

from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.endpoints.health import router as health_router
from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.logging import configure_logging, get_logger
from app.core.request_id import RequestIdMiddleware, get_request_id

logger = get_logger(__name__)


def _error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": get_request_id(request),
            }
        },
    )


def _http_status_code(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).name
    except ValueError:
        return "HTTP_ERROR"


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(request, exc.status_code, exc.code, exc.message)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        if isinstance(exc.detail, dict):
            code = str(exc.detail.get("code", _http_status_code(exc.status_code)))
            message = str(exc.detail.get("message", "Request failed"))
        else:
            code = _http_status_code(exc.status_code)
            message = str(exc.detail)
        return _error_response(request, exc.status_code, code, message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else None
        if first:
            location = ".".join(str(part) for part in first.get("loc", ()))
            message = f"{location}: {first.get('msg', 'Invalid request')}"
        else:
            message = "Invalid request"
        return _error_response(request, 422, "VALIDATION_ERROR", message)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error while processing request")
        return _error_response(
            request, 500, "INTERNAL_ERROR", "An unexpected error occurred"
        )


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="AI Incident Investigator API",
        version="0.1.0",
        description="Telemetry-driven incident investigation API (MVP).",
    )
    app.add_middleware(RequestIdMiddleware)

    register_exception_handlers(app)

    # Health checks live at the service root, not under /api/v1.
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
