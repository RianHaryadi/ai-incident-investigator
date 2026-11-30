"""Health and common error response schemas."""

from typing import Literal

from pydantic import BaseModel, Field

class HealthLive(BaseModel):
    status: Literal["ok"] = "ok"

class HealthReady(BaseModel):
    status: Literal["ready"] = "ready"
    database: Literal["ok"] = "ok"
    # Migration state as a coarse label: the exact revision id is internal
    # detail and never leaves the service.
    migrations: Literal["current"] = "current"

class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str

class ErrorResponse(BaseModel):
    error: ErrorBody = Field(...)
