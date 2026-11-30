"""Shared FastAPI dependencies for ingestion endpoints."""

from __future__ import annotations

import hmac

from fastapi import Header, Request

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.logging import get_logger

logger = get_logger(__name__)

# Header carrying the optional ingest credential (``INGEST_API_KEY``).
INGEST_KEY_HEADER = "X-Ingest-Key"
# Separate credential for state-changing operator endpoints.
OPERATOR_KEY_HEADER = "X-Operator-Key"


async def enforce_ingest_payload_limit(request: Request) -> None:
    """Reject request bodies larger than ``TELEMETRY_MAX_BATCH_BYTES``.

    The body has already been read and cached by FastAPI before dependencies
    run, so this measures the actual payload rather than trusting a header.
    """

    body = await request.body()
    maximum = get_settings().telemetry_max_batch_bytes
    if len(body) > maximum:
        raise ApiError(
            "PAYLOAD_TOO_LARGE",
            f"Request body is {len(body)} bytes; the maximum is {maximum}",
            status_code=413,
        )


async def enforce_ingest_auth(
    provided: str | None = Header(default=None, alias=INGEST_KEY_HEADER),
) -> None:
    """Require ``X-Ingest-Key`` when ``INGEST_API_KEY`` is configured.

    Local compatibility keeps the legacy open behaviour while the setting is
    unset; every other ``APP_ENV`` fails closed. Missing/mismatched headers
    return 401. The comparison is constant-time and the key is never echoed
    back or logged.
    """

    settings = get_settings()
    expected = settings.ingest_api_key
    if not expected:
        # Local compatibility only. Every other APP_ENV fails closed so a
        # missing credential can never silently expose the ingest endpoints.
        if settings.app_env.strip().lower() != "local":
            logger.warning("Ingest request rejected: no key configured outside local")
            raise ApiError(
                "INGEST_NOT_CONFIGURED",
                "Ingest API key is not configured for this environment",
                status_code=503,
            )
        return

    if provided is None or provided == "":
        logger.warning("Ingest request rejected: missing %s", INGEST_KEY_HEADER)
        raise ApiError(
            "INGEST_API_KEY_MISSING",
            f"Missing {INGEST_KEY_HEADER} header: this deployment requires "
            "an ingest API key",
            status_code=401,
        )

    if not hmac.compare_digest(
        provided.encode("utf-8"), expected.encode("utf-8")
    ):
        logger.warning("Ingest request rejected: invalid %s", INGEST_KEY_HEADER)
        raise ApiError(
            "INGEST_API_KEY_INVALID",
            f"Invalid {INGEST_KEY_HEADER} header",
            status_code=401,
        )


async def enforce_operator_auth(request: Request) -> str:
    """Authorize state-changing endpoints and return the server-side actor.

    The credential is separate from ``INGEST_API_KEY`` and is only accepted in
    the ``X-Operator-Key`` header. Missing/wrong values return 401; an unset
    key fails closed outside ``APP_ENV=local``. The key value is never logged
    or echoed back.
    """

    settings = get_settings()
    expected = settings.operator_api_key
    provided = request.headers.get(OPERATOR_KEY_HEADER)
    if not expected:
        if settings.app_env.strip().lower() != "local":
            logger.warning(
                "Operator request rejected: no key configured outside local"
            )
            raise ApiError(
                "OPERATOR_NOT_CONFIGURED",
                "Operator API key is not configured for this environment",
                status_code=503,
            )
        return settings.operator_actor

    if provided is None or provided == "":
        logger.warning("Operator request rejected: missing %s", OPERATOR_KEY_HEADER)
        raise ApiError(
            "OPERATOR_API_KEY_MISSING",
            f"Missing {OPERATOR_KEY_HEADER} header: this deployment requires "
            "an operator API key",
            status_code=401,
        )

    if not hmac.compare_digest(
        provided.encode("utf-8"), expected.encode("utf-8")
    ):
        logger.warning("Operator request rejected: invalid %s", OPERATOR_KEY_HEADER)
        raise ApiError(
            "OPERATOR_API_KEY_INVALID",
            f"Invalid {OPERATOR_KEY_HEADER} header",
            status_code=401,
        )
    return settings.operator_actor
