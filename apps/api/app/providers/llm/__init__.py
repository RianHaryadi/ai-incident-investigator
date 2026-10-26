"""LLM provider selection.

``LLM_PROVIDER=mock`` is the safe default and requires no API key. Detection
never imports this package for business logic; only the investigation service
does, and only inside the background task.
"""

from __future__ import annotations

from app.core.config import Settings
from app.providers.llm.base import (
    EvidenceInput,
    IncidentInput,
    InvestigationProvider,
    InvestigationRequest,
    InvestigationResult,
    PromptBudget,
    ProviderConfigurationError,
    ProviderError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    WindowInput,
)
from app.providers.llm.mock import MockInvestigationProvider
from app.providers.llm.openai_compatible import OpenAICompatibleProvider

__all__ = [
    "EvidenceInput",
    "IncidentInput",
    "InvestigationProvider",
    "InvestigationRequest",
    "InvestigationResult",
    "MockInvestigationProvider",
    "OpenAICompatibleProvider",
    "PromptBudget",
    "ProviderConfigurationError",
    "ProviderError",
    "ProviderResponseError",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "WindowInput",
    "get_provider",
]


def get_provider(settings: Settings) -> InvestigationProvider:
    """Build the configured provider without performing any I/O."""

    provider = (settings.llm_provider or "mock").strip().lower()
    if provider == "mock":
        return MockInvestigationProvider(
            mode=settings.llm_mock_mode, model=settings.llm_model
        )
    if provider in {"openai_compatible", "openai"}:
        return OpenAICompatibleProvider(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    raise ProviderConfigurationError(
        f"Unsupported LLM_PROVIDER {provider!r}; use mock or openai_compatible"
    )
