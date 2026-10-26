"""Reusable validation primitives for API contracts."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Annotated, Any

from pydantic import AfterValidator, StringConstraints

from app.core.config import get_settings

# Trim surrounding whitespace and reject empty/blank identifiers before they
# ever reach the database.
ServiceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
EnvironmentName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
]
MetricName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
UnitName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
]
VersionString = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
TraceId = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]


def ensure_utc(value: datetime) -> datetime:
    """Reject naive timestamps and normalise aware values to UTC.

    Naive timestamps are ambiguous, so they are rejected instead of silently
    assuming a server timezone.
    """

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(
            "timestamp must be timezone-aware (for example '2026-10-23T01:32:00Z')"
        )
    return value.astimezone(timezone.utc)


UtcDatetime = Annotated[datetime, AfterValidator(ensure_utc)]


def validate_json_object(value: dict[str, Any], field_name: str) -> dict[str, Any]:
    """Ensure a JSON object is serialisable and within the configured size."""

    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a valid JSON object") from exc

    max_bytes = get_settings().telemetry_attributes_max_bytes
    if len(encoded.encode("utf-8")) > max_bytes:
        raise ValueError(f"{field_name} must be at most {max_bytes} bytes when serialised")
    return value
