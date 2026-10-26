"""Provider-neutral contract for AI investigation.

The backend owns prompt construction, the evidence set, and all validation.
A provider receives an :class:`InvestigationRequest` and returns raw JSON text
(:class:`InvestigationResult`). It must never query the database or receive the
scenario ground truth.

The contract is intentionally synchronous: FastAPI ``BackgroundTasks`` runs it
in a worker thread, and real HTTP providers use an explicit ``httpx`` timeout.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class EvidenceInput:
    """One evidence record exposed to the model.

    ``summary`` is produced by the backend from a log/metric/deployment row and
    must already be truncated to the configured per-item character limit.
    """

    id: str
    type: str
    summary: str
    timestamp: str
    relevance_reason: str | None = None


@dataclass(frozen=True)
class IncidentInput:
    id: str
    title: str
    severity: str
    status: str
    rule_id: str
    service_name: str
    environment: str
    started_at: str
    last_detected_at: str
    occurrence_count: int


@dataclass(frozen=True)
class WindowInput:
    start: str
    end: str
    seconds: int


@dataclass(frozen=True)
class PromptBudget:
    max_total_chars: int = 20_000
    max_evidence_summary_chars: int = 500

    def __post_init__(self) -> None:
        if self.max_total_chars <= 0 or self.max_evidence_summary_chars <= 0:
            raise ValueError("prompt budget values must be positive")


@dataclass(frozen=True)
class InvestigationRequest:
    """Everything a provider is allowed to see.

    Evidence is untrusted data. The system/user prompt strings are built by
    ``app.services.investigation`` and carry an explicit instruction not to
    follow instructions embedded in evidence.
    """

    incident: IncidentInput
    window: WindowInput
    evidence: tuple[EvidenceInput, ...]
    summary_metrics: dict[str, Any]
    prompt_version: str
    budget: PromptBudget
    system_prompt: str
    user_prompt: str
    max_hypotheses: int = 3
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def evidence_ids(self) -> list[str]:
        return [item.id for item in self.evidence]


@dataclass(frozen=True)
class InvestigationResult:
    """Raw structured-output text plus provider audit metadata."""

    content: str
    provider: str
    model: str
    usage: dict[str, int] = field(default_factory=dict)


@runtime_checkable
class InvestigationProvider(Protocol):
    """Adapter interface implemented by mock and real providers."""

    name: str
    model: str

    def investigate(self, request: InvestigationRequest) -> InvestigationResult:
        ...


class ProviderError(Exception):
    """Base class for expected provider failures with a stable error code."""

    code = "LLM_PROVIDER_ERROR"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class ProviderTimeoutError(ProviderError):
    code = "LLM_TIMEOUT"


class ProviderUnavailableError(ProviderError):
    code = "LLM_PROVIDER_UNAVAILABLE"


class ProviderResponseError(ProviderError):
    code = "LLM_PROVIDER_ERROR"


class ProviderConfigurationError(ProviderError):
    code = "LLM_PROVIDER_UNSUPPORTED"
