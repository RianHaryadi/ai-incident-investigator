"""Shared FastAPI dependencies for ingestion endpoints."""

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import ApiError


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
