"""Health endpoints.

``/health/live`` must never touch the database: it only proves that the API
process can serve requests. ``/health/ready`` checks required dependencies:
the database answers ``SELECT 1`` *and* the applied Alembic revisions match
every head migration, so a stale or empty schema is reported as not ready.

The readiness failure message stays generic on purpose: it must not leak
revision ids, table names, or connection details.
"""

from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import get_engine
from app.core.logging import get_logger
from app.core.request_id import get_request_id
from app.schemas.health import ErrorResponse, HealthLive, HealthReady

router = APIRouter(tags=["health"])
logger = get_logger(__name__)

# Ready but not migrated: the schema does not match the head migrations.
NOT_READY_MESSAGE = "Service is not ready"


def _migrations_directory() -> Path:
    """Return the directory holding the Alembic migration scripts.

    The location comes from ``ALEMBIC_SCRIPT_LOCATION`` so it never depends
    on where the installed package happens to live. A relative value is
    resolved against the working directory, the same convention Alembic's own
    ``script_location`` uses; when that directory does not exist there, the
    directory next to the installed package is used as a fallback so a local
    checkout keeps working from any working directory.
    """

    location = Path(get_settings().alembic_script_location)
    if location.is_absolute():
        return location

    from_working_directory = Path.cwd() / location
    if from_working_directory.is_dir():
        return from_working_directory

    import app

    return Path(app.__file__).resolve().parent.parent / location


def _expected_migration_heads() -> set[str]:
    """Return every head revision the code expects the database to carry."""

    config = Config()
    config.set_main_option("script_location", str(_migrations_directory()))
    return set(ScriptDirectory.from_config(config).get_heads())


def _current_migration_heads(connection) -> set[str]:
    """Return the revisions currently recorded in the database.

    An empty set means the database carries no migration state at all: either
    the version table is missing or no migration has been applied.
    """

    try:
        context = MigrationContext.configure(connection)
        return set(context.get_current_heads())
    except Exception:
        # Missing version table, unreadable metadata, or a dialect that cannot
        # report it: treat it as "no migration applied" and let the caller
        # report the service as not ready.
        logger.warning("Could not read the migration state", exc_info=True)
        return set()


def _not_ready_response(request: Request, reason: str) -> JSONResponse:
    logger.warning("Readiness check failed: %s", reason)
    return JSONResponse(
        status_code=503,
        content={
            "error": {
                "code": "NOT_READY",
                "message": NOT_READY_MESSAGE,
                "request_id": get_request_id(request),
            }
        },
    )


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
            current_heads = _current_migration_heads(connection)
    except Exception:
        return _not_ready_response(request, "database unavailable")

    try:
        expected_heads = _expected_migration_heads()
    except Exception:
        logger.warning("Could not read the expected migration heads", exc_info=True)
        return _not_ready_response(request, "migration metadata unavailable")

    if not expected_heads:
        return _not_ready_response(request, "no migration head found")

    if current_heads != expected_heads:
        # Stale or empty schema: the service must not accept traffic.
        return _not_ready_response(request, "database schema is not up to date")

    return HealthReady()
