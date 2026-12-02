"""Generic JSON ticket webhook adapter."""

from __future__ import annotations

from dataclasses import asdict

import httpx

from app.providers.tickets.base import (
    TicketRequest,
    TicketResult,
    TicketProviderResponseError,
    TicketProviderTimeoutError,
    TicketProviderUnavailableError,
)


class WebhookTicketProvider:
    name = "webhook"

    def __init__(
        self,
        *,
        url: str,
        timeout_seconds: float,
        auth_header: str | None = None,
        auth_value: str | None = None,
    ) -> None:
        self._url = url
        self._timeout = timeout_seconds
        self._auth_header = auth_header
        self._auth_value = auth_value

    def submit(self, request: TicketRequest) -> TicketResult:
        deployment_input = request.deployment
        deployment = asdict(deployment_input) if deployment_input else None
        if deployment_input is not None and deployment is not None:
            deployment["deployed_at"] = deployment_input.deployed_at.isoformat()
        payload = {
            "incident_id": str(request.incident_id),
            "service": request.service,
            "environment": request.environment,
            "title": request.title,
            "severity": request.severity,
            "summary": request.summary,
            "failed_checks": list(request.failed_checks),
            "deployment": deployment,
            "investigation_hypothesis": request.investigation_hypothesis,
            "incident_url": request.incident_url,
            "idempotency_key": request.idempotency_key,
            "event": request.event,
        }
        headers = {
            "Content-Type": "application/json",
            "Idempotency-Key": request.idempotency_key,
        }
        if self._auth_header and self._auth_value:
            headers[self._auth_header] = self._auth_value
        try:
            response = httpx.post(
                self._url,
                json=payload,
                headers=headers,
                timeout=self._timeout,
            )
        except httpx.TimeoutException:
            raise TicketProviderTimeoutError("Ticket provider timed out") from None
        except httpx.HTTPError:
            raise TicketProviderUnavailableError("Ticket provider unavailable") from None
        if not 200 <= response.status_code < 300:
            raise TicketProviderResponseError(
                f"Ticket provider returned HTTP {response.status_code}"
            )
        try:
            body = response.json()
        except ValueError:
            raise TicketProviderResponseError(
                "Ticket provider response was not a valid JSON object"
            ) from None
        if not isinstance(body, dict):
            raise TicketProviderResponseError(
                "Ticket provider response was not a valid JSON object"
            )
        ticket_id = body.get("ticket_id")
        ticket_url = body.get("ticket_url")
        if ticket_id is not None and (not isinstance(ticket_id, str) or not ticket_id):
            raise TicketProviderResponseError("Ticket provider ticket_id was invalid")
        if ticket_url is not None and (not isinstance(ticket_url, str) or not ticket_url):
            raise TicketProviderResponseError("Ticket provider ticket_url was invalid")
        return TicketResult(
            provider=self.name,
            ticket_id=ticket_id,
            ticket_url=ticket_url,
        )
