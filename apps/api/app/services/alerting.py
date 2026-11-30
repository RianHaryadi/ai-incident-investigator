"""Best-effort alerting: Telegram bot + generic webhook (C).

Never raises: alert delivery must not break detection or investigation.
Called synchronously after commit so DB state is durable first.
"""

from __future__ import annotations

import urllib.parse
import urllib.request
from uuid import UUID

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)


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
