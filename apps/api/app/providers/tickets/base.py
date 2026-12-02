"""Provider-neutral ticket lifecycle contract."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID


@dataclass(frozen=True)
class DeploymentInput:
    version: str
    commit: str | None
    deployed_at: datetime
    source: str | None


@dataclass(frozen=True)
class TicketRequest:
    incident_id: UUID
    service: str
    environment: str
    title: str
    severity: str
    summary: str
    failed_checks: tuple[str, ...]
    deployment: DeploymentInput | None
    investigation_hypothesis: str | None
    incident_url: str
    idempotency_key: str
    event: Literal["create", "update", "resolve"]


@dataclass(frozen=True)
class TicketResult:
    provider: str
    ticket_id: str | None = None
    ticket_url: str | None = None


@runtime_checkable
class TicketProvider(Protocol):
    name: str

    def submit(self, request: TicketRequest) -> TicketResult:
        ...


class TicketProviderError(Exception):
    code = "TICKET_PROVIDER_ERROR"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class TicketProviderTimeoutError(TicketProviderError):
    code = "TICKET_TIMEOUT"


class TicketProviderUnavailableError(TicketProviderError):
    code = "TICKET_PROVIDER_UNAVAILABLE"


class TicketProviderResponseError(TicketProviderError):
    code = "TICKET_PROVIDER_RESPONSE_ERROR"


class TicketProviderConfigurationError(TicketProviderError):
    code = "TICKET_PROVIDER_CONFIGURATION_ERROR"
