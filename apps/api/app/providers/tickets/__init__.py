"""Ticket provider selection."""

from app.core.config import Settings
from app.providers.tickets.base import (
    DeploymentInput,
    TicketProvider,
    TicketProviderConfigurationError,
    TicketProviderError,
    TicketProviderResponseError,
    TicketProviderTimeoutError,
    TicketProviderUnavailableError,
    TicketRequest,
    TicketResult,
)
from app.providers.tickets.none import NoneTicketProvider
from app.providers.tickets.webhook import WebhookTicketProvider

__all__ = [
    "DeploymentInput",
    "NoneTicketProvider",
    "TicketProvider",
    "TicketProviderConfigurationError",
    "TicketProviderError",
    "TicketProviderResponseError",
    "TicketProviderTimeoutError",
    "TicketProviderUnavailableError",
    "TicketRequest",
    "TicketResult",
    "WebhookTicketProvider",
    "get_ticket_provider",
]


def get_ticket_provider(settings: Settings) -> TicketProvider:
    provider = (settings.ticket_provider or "none").strip().lower()
    if provider == "none":
        return NoneTicketProvider()
    if provider != "webhook":
        raise TicketProviderConfigurationError("Unsupported TICKET_PROVIDER")
    url = (settings.ticket_webhook_url or "").strip()
    if not url:
        raise TicketProviderConfigurationError("TICKET_WEBHOOK_URL is required")
    raw_header = settings.ticket_webhook_auth_header
    raw_value = settings.ticket_webhook_auth_value
    header = raw_header if raw_header and raw_header.strip() else None
    value = raw_value if raw_value and raw_value.strip() else None
    if bool(header) != bool(value):
        raise TicketProviderConfigurationError(
            "TICKET_WEBHOOK_AUTH_HEADER and TICKET_WEBHOOK_AUTH_VALUE must be set together"
        )
    return WebhookTicketProvider(
        url=url,
        timeout_seconds=settings.ticket_timeout_seconds,
        auth_header=header,
        auth_value=value,
    )
