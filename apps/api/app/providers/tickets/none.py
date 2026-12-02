"""Disabled ticket provider."""

from app.providers.tickets.base import TicketRequest, TicketResult


class NoneTicketProvider:
    name = "none"

    def submit(self, request: TicketRequest) -> TicketResult:
        return TicketResult(provider=self.name)
