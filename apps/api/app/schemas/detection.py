"""Contracts for the deterministic detection engine (T3)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.validation import EnvironmentName, ServiceName, UtcDatetime

DetectionAction = Literal[
    "created",
    "updated",
    "unchanged",
    "not_triggered",
    "insufficient_sample",
    "auto_resolved",
]


class DetectionRunRequest(BaseModel):
    """Optional evaluation scope.

    ``from``/``to`` describe an explicit UTC window. When only one boundary is
    supplied the other is derived from ``window_seconds`` (or the configured
    default). With neither boundary the window ends at the current UTC time.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    service_name: ServiceName | None = None
    environment: EnvironmentName | None = None
    from_: UtcDatetime | None = Field(default=None, alias="from")
    to: UtcDatetime | None = None
    window_seconds: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _check_window_order(self) -> "DetectionRunRequest":
        if self.from_ is not None and self.to is not None:
            if self.from_ >= self.to:
                raise ValueError("'from' must be earlier than 'to'")
        return self


class DetectionResultItem(BaseModel):
    service: str
    environment: str
    rule: str
    triggered: bool
    reason: str
    incident_id: UUID | None = None
    action: DetectionAction


class DetectionRunResponse(BaseModel):
    evaluated_services: int
    evaluated_rules: int
    incidents_created: int
    incidents_updated: int
    results: list[DetectionResultItem]
