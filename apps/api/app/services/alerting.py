"""Best-effort alerting: Telegram bot + generic webhook (C).

Never raises: alert delivery must not break detection or investigation.
Called synchronously after commit so DB state is durable first.
"""

from __future__ import annotations

import hashlib
import urllib.parse
import urllib.request
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.providers.tickets import (
    DeploymentInput,
    TicketProviderError,
    TicketRequest,
    TicketResult,
    get_ticket_provider,
)
from app.repositories import detection as detection_repository
from app.repositories import investigations as investigation_repository
from app.schemas.enums import InvestigationStatus
from app.smoke.probe import FAILURE_REASONS

logger = get_logger(__name__)


def ticket_idempotency_key(fingerprint: str, deployment_event_id: UUID | None) -> str:
    value = f"{fingerprint}:{deployment_event_id or 'none'}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def build_ticket_request(
    session: Session,
    *,
    incident_id: UUID,
    event: Literal["create", "update", "resolve"],
    settings: Settings,
) -> TicketRequest:
    row = detection_repository.get_incident(session, incident_id)
    if row is None:
        raise LookupError("Incident not found")
    incident, service, _ = row
    evidence = investigation_repository.list_evidence(session, incident.id)
    deployments = [deployment for _, _, _, deployment in evidence if deployment]
    deployment = max(deployments, key=lambda item: item.deployed_at, default=None)
    deployment_input = None
    deployment_id = None
    if deployment is not None:
        deployment_id = deployment.id
        metadata = deployment.metadata_ or {}
        commit = metadata.get("commit")
        source = metadata.get("source")
        deployment_input = DeploymentInput(
            version=deployment.version,
            commit=commit if isinstance(commit, str) else None,
            deployed_at=deployment.deployed_at,
            source=source if isinstance(source, str) else None,
        )
    failed_checks = tuple(
        sorted(
            {
                check
                for _, _, metric, _ in evidence
                if metric is not None
                and metric.metric_name == "smoke_check_failed"
                and metric.value == 1
                and isinstance((check := metric.labels.get("check")), str)
                and check
            }
        )
    )
    # Why the checks failed. Only the closed set of probe reasons is trusted:
    # the ingest endpoint is open to any producer holding the ingest key, so a
    # free-text ``reason`` label must never reach a ticket.
    failure_reasons = tuple(
        sorted(
            {
                reason
                for _, _, metric, _ in evidence
                if metric is not None
                and metric.metric_name == "smoke_check_failed"
                and metric.value == 1
                and isinstance((reason := metric.labels.get("reason")), str)
                and reason in FAILURE_REASONS
            }
        )
    )
    hypothesis = None
    for investigation in investigation_repository.list_investigations(
        session, incident.id
    ):
        if investigation.status is InvestigationStatus.COMPLETED:
            hypotheses = investigation_repository.list_hypotheses(
                session, investigation.id
            )
            rank_one = next((item for item in hypotheses if item.rank == 1), None)
            hypothesis = rank_one.cause if rank_one else None
            break
    summary = (
        f"{incident.title}; rule={incident.rule_id}; "
        f"failed_checks={','.join(failed_checks) or 'none'}; "
        f"failure_reasons={','.join(failure_reasons) or 'none'}"
    )[:1000]
    base = (settings.ticket_incident_base_url or "").rstrip("/")
    incident_url = (
        f"{base}/incidents/{incident.id}"
        if base
        else f"/api/v1/incidents/{incident.id}"
    )
    return TicketRequest(
        incident_id=incident.id,
        service=service.name,
        environment=service.environment,
        title=incident.title,
        severity=incident.severity.value,
        summary=summary,
        failed_checks=failed_checks,
        deployment=deployment_input,
        investigation_hypothesis=hypothesis,
        incident_url=incident_url,
        idempotency_key=ticket_idempotency_key(
            incident.fingerprint, deployment_id
        ),
        event=event,
    )


def send_ticket(
    settings: Settings,
    incident_id: UUID,
    *,
    event: Literal["create", "update", "resolve"],
    session: Session | None = None,
) -> TicketResult | None:
    """Submit and persist a ticket without raising into incident lifecycle."""

    own_session = session is None
    ticket_session = session or get_session_factory()()
    try:
        provider = get_ticket_provider(settings)
        if provider.name == "none":
            return None
        request = build_ticket_request(
            ticket_session,
            incident_id=incident_id,
            event=event,
            settings=settings,
        )
        result = provider.submit(request)
        row = detection_repository.get_incident(ticket_session, incident_id)
        if row is None:
            raise LookupError("Incident not found")
        incident = row[0]
        if result.ticket_id is not None:
            incident.ticket_id = result.ticket_id
        if result.ticket_url is not None:
            incident.ticket_url = result.ticket_url
        ticket_session.commit()
        return result
    except Exception as exc:
        ticket_session.rollback()
        code = exc.code if isinstance(exc, TicketProviderError) else "TICKET_INTERNAL_ERROR"
        logger.warning(
            "Ticket delivery failed incident_id=%s code=%s", incident_id, code
        )
        return None
    finally:
        if own_session:
            ticket_session.close()


def _post_json(url: str, payload: dict, timeout: float) -> None:
    body = (
        __import__("json").dumps(payload, ensure_ascii=False).encode("utf-8")
    )
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout):
        pass


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def send_telegram(
    settings: Settings,
    *,
    text: str,
    parse_mode: str = "HTML",
) -> bool:
    token = settings.alert_telegram_bot_token
    chat_id = settings.alert_telegram_chat_id
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": text, "parse_mode": parse_mode}
    try:
        _post_json(url, payload, settings.alert_timeout_seconds)
    except Exception:
        logger.warning("Telegram alert failed", exc_info=True)
        return False
    logger.info("Telegram alert delivered")
    return True


def send_webhook(settings: Settings, *, payload: dict) -> bool:
    url = settings.alert_webhook_url
    if not url:
        return False
    try:
        _post_json(url, payload, settings.alert_timeout_seconds)
    except Exception:
        logger.warning("Webhook alert failed", exc_info=True)
        return False
    return True


def incident_text(
    *,
    event: str,
    title: str,
    severity: str,
    service: str,
    environment: str,
    incident_id: UUID,
    reason: str,
) -> str:
    lines = [
        f"<b>[investigator] { _escape_html(event)}</b>",
        f"{_escape_html(title)}",
        f"severity: {_escape_html(severity)}",
        f"service: {_escape_html(service)}/{_escape_html(environment)}",
        f"incident: <code>{incident_id}</code>",
        _escape_html(reason[:500]),
    ]
    return "\n".join(lines)


def investigation_text(
    *,
    title: str,
    service: str,
    environment: str,
    investigation_id: UUID,
    status: str,
    conclusion: str | None,
) -> str:
    lines = [
        "<b>[investigator] investigation " + _escape_html(status) + "</b>",
        f"{_escape_html(title)}",
        f"service: {_escape_html(service)}/{_escape_html(environment)}",
        f"investigation: <code>{investigation_id}</code>",
        f"conclusion: {_escape_html(conclusion or '-')}",
    ]
    return "\n".join(lines)


def notify_incident_created(
    settings: Settings,
    *,
    title: str,
    severity: str,
    service: str,
    environment: str,
    incident_id: UUID,
    reason: str,
) -> None:
    """Fire-and-forget: telegram + webhook, never raises."""
    text = incident_text(
        event="incident created",
        title=title,
        severity=severity,
        service=service,
        environment=environment,
        incident_id=incident_id,
        reason=reason,
    )
    send_telegram(settings, text=text)
    send_webhook(
        settings,
        payload={
            "event": "incident.created",
            "incident_id": str(incident_id),
            "title": title,
            "severity": severity,
            "service": service,
            "environment": environment,
            "reason": reason,
        },
    )
    send_ticket(settings, incident_id, event="create")


def notify_incident_resolved(
    settings: Settings,
    *,
    title: str,
    severity: str,
    service: str,
    environment: str,
    incident_id: UUID,
    resolved_by: str,
) -> None:
    """Fire-and-forget: telegram + webhook, never raises."""
    text = incident_text(
        event=f"incident resolved by {resolved_by}",
        title=title,
        severity=severity,
        service=service,
        environment=environment,
        incident_id=incident_id,
        reason=f"resolved by {resolved_by}",
    )
    send_telegram(settings, text=text)
    send_webhook(
        settings,
        payload={
            "event": "incident.resolved",
            "incident_id": str(incident_id),
            "title": title,
            "severity": severity,
            "service": service,
            "environment": environment,
            "resolved_by": resolved_by,
        },
    )
    send_ticket(settings, incident_id, event="resolve")


def notify_investigation_done(
    settings: Settings,
    *,
    title: str,
    service: str,
    environment: str,
    investigation_id: UUID,
    status: str,
    conclusion: str | None,
) -> None:
    text = investigation_text(
        title=title,
        service=service,
        environment=environment,
        investigation_id=investigation_id,
        status=status,
        conclusion=conclusion,
    )
    send_telegram(settings, text=text)
    send_webhook(
        settings,
        payload={
            "event": "investigation.done",
            "investigation_id": str(investigation_id),
            "title": title,
            "service": service,
            "environment": environment,
            "status": status,
            "conclusion": conclusion,
        },
    )
