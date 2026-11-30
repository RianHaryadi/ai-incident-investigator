"""Contracts for telemetry ingestion and deployments."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

from app.core.config import get_settings
from app.schemas.enums import Severity
from app.schemas.validation import (
    EnvironmentName,
    MetricName,
    ServiceName,
    TraceId,
    UnitName,
    UtcDatetime,
    VersionString,
    validate_json_object,
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LogEventIn(_StrictModel):
    service_name: ServiceName
    environment: EnvironmentName
    occurred_at: UtcDatetime
    severity: Severity
    message: str = Field(min_length=1)
    trace_id: TraceId | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)

    @field_validator("severity", mode="before")
    @classmethod
    def _normalise_severity(cls, value: object) -> object:
        """Accept ``ERROR`` as well as ``error`` and store the canonical value."""

        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("message")
    @classmethod
    def _check_message_size(cls, value: str) -> str:
        max_bytes = get_settings().telemetry_message_max_bytes
        if len(value.encode("utf-8")) > max_bytes:
            raise ValueError(f"message must be at most {max_bytes} bytes UTF-8")
        return value

    @field_validator("attributes")
    @classmethod
    def _check_attributes(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value, "attributes")


class MetricPointIn(_StrictModel):
    service_name: ServiceName
    environment: EnvironmentName
    metric_name: MetricName
    value: float = Field(allow_inf_nan=False)
    unit: UnitName
    recorded_at: UtcDatetime
    labels: dict[str, Any] = Field(default_factory=dict)

    @field_validator("labels")
    @classmethod
    def _check_labels(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value, "labels")


class DeploymentIn(_StrictModel):
    service_name: ServiceName
    environment: EnvironmentName
    version: VersionString
    deployed_at: UtcDatetime
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def _check_metadata(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value, "metadata")


class LogIngestBatch(BaseModel):
    """Envelope kept loose on purpose.

    Each element is validated individually by the service layer so one bad
    event does not reject the rest of the batch (partial accept).
    """

    model_config = ConfigDict(extra="forbid")

    events: list[Any] = Field(min_length=1)


class MetricIngestBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[Any] = Field(min_length=1)


class IngestErrorItem(BaseModel):
    index: int
    reason: str


class IngestResult(BaseModel):
    accepted: int
    rejected: int
    errors: list[IngestErrorItem] = Field(default_factory=list)


class LogEventOut(BaseModel):
    """Read-only analytics view of one stored log event."""

    id: UUID
    service_name: str
    environment: str
    severity: Severity
    message: str
    trace_id: str | None = None
    occurred_at: datetime
    attributes: dict[str, Any] = Field(default_factory=dict)


class MetricPointOut(BaseModel):
    """Read-only analytics view of one stored metric point."""

    id: UUID
    service_name: str
    environment: str
    metric_name: str
    value: float
    unit: str
    recorded_at: datetime
    labels: dict[str, Any] = Field(default_factory=dict)


class LogQueryResponse(BaseModel):
    """Paginated log query result; ``total`` counts every matching row."""

    items: list[LogEventOut]
    total: int
    limit: int
    offset: int


class MetricQueryResponse(BaseModel):
    items: list[MetricPointOut]
    total: int
    limit: int
    offset: int


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    environment: str
    created_at: datetime


class DeploymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    service_id: UUID
    version: str
    environment: str
    deployed_at: datetime
    metadata: dict[str, Any] = Field(
        validation_alias=AliasChoices("metadata_", "metadata")
    )
