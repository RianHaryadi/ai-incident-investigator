"""Ticket provider contract and lifecycle integration (SMOKE-5)."""

from __future__ import annotations

import hashlib
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.core.config import Settings


BASE = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
SMOKE_BASE = BASE.replace(year=2025)


def settings(**overrides) -> Settings:
    values = {
        "app_env": "local",
        "ticket_provider": "none",
        "ticket_webhook_url": None,
        "ticket_webhook_auth_header": None,
        "ticket_webhook_auth_value": None,
        "ticket_timeout_seconds": 5,
        "alert_telegram_bot_token": None,
        "alert_telegram_chat_id": None,
        "alert_webhook_url": None,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def request(*, event: str = "create", deployment_id=None):
    from app.providers.tickets import DeploymentInput, TicketRequest

    deployment = None
    if deployment_id is not None:
        deployment = DeploymentInput(
            version="v1.2.3",
            commit="abc123",
            deployed_at=BASE,
            source="ci",
        )
    return TicketRequest(
        incident_id=uuid4(),
        service="checkout-api",
        environment="demo",
        title="Smoke check failed",
        severity="error",
        summary="Smoke check failed for checkout-api/demo: health.",
        failed_checks=("health",),
        deployment=deployment,
        investigation_hypothesis=None,
        incident_url="/api/v1/incidents/incident-id",
        idempotency_key="stable-key",
        event=event,
    )


def test_none_provider_performs_no_network_call(monkeypatch) -> None:
    from app.providers.tickets import NoneTicketProvider, get_ticket_provider

    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("network must not be called")
        ),
    )
    provider = get_ticket_provider(settings())

    result = provider.submit(request())

    assert isinstance(provider, NoneTicketProvider)
    assert result.provider == "none"
    assert result.ticket_id is None
    assert result.ticket_url is None


def test_ticket_contract_is_frozen() -> None:
    value = request()

    with pytest.raises(FrozenInstanceError):
        value.event = "update"  # type: ignore[misc]


@pytest.mark.parametrize(
    "values",
    [
        {"ticket_provider": "jira"},
        {"ticket_provider": "webhook", "ticket_webhook_url": None},
        {
            "ticket_provider": "webhook",
            "ticket_webhook_url": "https://tickets.example.invalid/hook",
            "ticket_webhook_auth_header": "X-Ticket-Key",
            "ticket_webhook_auth_value": None,
        },
        {
            "ticket_provider": "webhook",
            "ticket_webhook_url": "https://tickets.example.invalid/hook",
            "ticket_webhook_auth_header": None,
            "ticket_webhook_auth_value": "secret-placeholder",
        },
    ],
)
def test_factory_rejects_unsupported_or_misconfigured_provider(values) -> None:
    from app.providers.tickets import TicketProviderConfigurationError, get_ticket_provider

    with pytest.raises(TicketProviderConfigurationError):
        get_ticket_provider(settings(**values))


def test_webhook_posts_exact_json_headers_and_timeout(monkeypatch) -> None:
    from app.providers.tickets import get_ticket_provider

    captured = {}

    def post(url, *, json, headers, timeout):
        captured.update(url=url, json=json, headers=headers, timeout=timeout)
        return httpx.Response(
            200,
            json={"ticket_id": "INC-42", "ticket_url": "https://tickets.invalid/42"},
        )

    monkeypatch.setattr(httpx, "post", post)
    provider = get_ticket_provider(
        settings(
            ticket_provider="webhook",
            ticket_webhook_url="https://tickets.example.invalid/hook?private=query",
            ticket_webhook_auth_header="X-Ticket-Key",
            ticket_webhook_auth_value="secret-placeholder",
            ticket_timeout_seconds=3.5,
        )
    )
    value = request(deployment_id=uuid4())

    result = provider.submit(value)

    assert captured == {
        "url": "https://tickets.example.invalid/hook?private=query",
        "json": {
            "incident_id": str(value.incident_id),
            "service": "checkout-api",
            "environment": "demo",
            "title": "Smoke check failed",
            "severity": "error",
            "summary": "Smoke check failed for checkout-api/demo: health.",
            "failed_checks": ["health"],
            "deployment": {
                "version": "v1.2.3",
                "commit": "abc123",
                "deployed_at": BASE.isoformat(),
                "source": "ci",
            },
            "investigation_hypothesis": None,
            "incident_url": "/api/v1/incidents/incident-id",
            "idempotency_key": "stable-key",
            "event": "create",
        },
        "headers": {
            "Content-Type": "application/json",
            "Idempotency-Key": "stable-key",
            "X-Ticket-Key": "secret-placeholder",
        },
        "timeout": 3.5,
    }
    assert result.provider == "webhook"
    assert result.ticket_id == "INC-42"
    assert result.ticket_url == "https://tickets.invalid/42"


def test_webhook_omits_auth_when_absent_and_accepts_optional_fields(monkeypatch) -> None:
    from app.providers.tickets import get_ticket_provider

    captured = {}

    def post(url, *, json, headers, timeout):
        captured["headers"] = headers
        return httpx.Response(204, json={})

    monkeypatch.setattr(httpx, "post", post)
    provider = get_ticket_provider(
        settings(
            ticket_provider="webhook",
            ticket_webhook_url="https://tickets.example.invalid/hook",
        )
    )

    result = provider.submit(request())

    assert captured["headers"] == {
        "Content-Type": "application/json",
        "Idempotency-Key": "stable-key",
    }
    assert result.ticket_id is None
    assert result.ticket_url is None


@pytest.mark.parametrize(
    ("failure", "error_name", "code"),
    [
        (httpx.ReadTimeout("secret timeout"), "TicketProviderTimeoutError", "TICKET_TIMEOUT"),
        (
            httpx.ConnectError("secret transport"),
            "TicketProviderUnavailableError",
            "TICKET_PROVIDER_UNAVAILABLE",
        ),
    ],
)
def test_webhook_maps_network_errors_without_secret_leak(
    monkeypatch, failure, error_name, code
) -> None:
    import app.providers.tickets as tickets

    def post(*args, **kwargs):
        raise failure

    monkeypatch.setattr(httpx, "post", post)
    provider = tickets.get_ticket_provider(
        settings(
            ticket_provider="webhook",
            ticket_webhook_url="https://tickets.invalid/hook?token=url-secret",
            ticket_webhook_auth_header="X-Secret",
            ticket_webhook_auth_value="auth-secret",
        )
    )

    with pytest.raises(getattr(tickets, error_name)) as excinfo:
        provider.submit(request())

    assert excinfo.value.code == code
    assert "secret" not in str(excinfo.value).lower()
    assert "tickets.invalid" not in str(excinfo.value)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(500, text="response-secret"), "HTTP 500"),
        (httpx.Response(200, text="not-json-secret"), "valid JSON object"),
        (httpx.Response(200, json=[]), "valid JSON object"),
        (httpx.Response(200, json={"ticket_id": 42}), "ticket_id"),
        (httpx.Response(200, json={"ticket_url": ""}), "ticket_url"),
    ],
)
def test_webhook_rejects_bad_responses_without_body_leak(
    monkeypatch, response, message
) -> None:
    from app.providers.tickets import TicketProviderResponseError, get_ticket_provider

    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: response)
    provider = get_ticket_provider(
        settings(
            ticket_provider="webhook",
            ticket_webhook_url="https://tickets.invalid/hook",
        )
    )

    with pytest.raises(TicketProviderResponseError) as excinfo:
        provider.submit(request())

    assert message in str(excinfo.value)
    assert "response-secret" not in str(excinfo.value)
    assert "not-json-secret" not in str(excinfo.value)


def test_idempotency_key_is_exact_and_event_independent() -> None:
    from app.services.alerting import ticket_idempotency_key

    fingerprint = "incident-fingerprint"
    deployment_id = uuid4()
    expected = hashlib.sha256(
        f"{fingerprint}:{deployment_id}".encode("utf-8")
    ).hexdigest()

    assert ticket_idempotency_key(fingerprint, deployment_id) == expected
    assert ticket_idempotency_key(fingerprint, None) == hashlib.sha256(
        f"{fingerprint}:none".encode("utf-8")
    ).hexdigest()


def test_request_assembly_uses_linked_rows_and_latest_completed_hypothesis(db) -> None:
    from app.models import (
        DeploymentEvent,
        Incident,
        IncidentEvidence,
        Investigation,
        InvestigationHypothesis,
        MetricPoint,
        Service,
    )
    from app.schemas.enums import InvestigationStatus, Severity
    from app.services.alerting import build_ticket_request

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status="open",
        started_at=BASE,
        rule_id="smoke_check_failed",
        occurrence_count=1,
        last_detected_at=BASE,
        fingerprint="smoke-fingerprint",
    )
    db.add(incident)
    db.flush()
    old_deploy = DeploymentEvent(
        service_id=service.id,
        version="v1",
        environment="demo",
        deployed_at=BASE,
        metadata_={"commit": "old", "source": "manual"},
    )
    latest_deploy = DeploymentEvent(
        service_id=service.id,
        version="v2",
        environment="demo",
        deployed_at=BASE.replace(hour=13),
        metadata_={"commit": "new", "source": "ci", "secret": "do-not-copy"},
    )
    failed_b = MetricPoint(
        service_id=service.id,
        metric_name="smoke_check_failed",
        value=1,
        unit="boolean",
        recorded_at=BASE,
        labels={"check": "z-health"},
    )
    failed_a = MetricPoint(
        service_id=service.id,
        metric_name="smoke_check_failed",
        value=1,
        unit="boolean",
        recorded_at=BASE,
        labels={"check": "a-health"},
    )
    ignored = MetricPoint(
        service_id=service.id,
        metric_name="smoke_check_failed",
        value=0,
        unit="boolean",
        recorded_at=BASE,
        labels={"check": "ignored"},
    )
    db.add_all([old_deploy, latest_deploy, failed_b, failed_a, ignored])
    db.flush()
    db.add_all(
        [
            IncidentEvidence(incident_id=incident.id, deployment_event_id=old_deploy.id),
            IncidentEvidence(incident_id=incident.id, deployment_event_id=latest_deploy.id),
            IncidentEvidence(incident_id=incident.id, metric_point_id=failed_b.id),
            IncidentEvidence(incident_id=incident.id, metric_point_id=failed_a.id),
            IncidentEvidence(incident_id=incident.id, metric_point_id=ignored.id),
        ]
    )
    completed = Investigation(
        incident_id=incident.id,
        status=InvestigationStatus.COMPLETED,
        provider="mock",
        model="mock-model",
    )
    queued = Investigation(
        incident_id=incident.id,
        status=InvestigationStatus.QUEUED,
        provider="mock",
        model="mock-model",
    )
    db.add_all([completed, queued])
    db.flush()
    db.add(
        InvestigationHypothesis(
            investigation_id=completed.id,
            rank=1,
            cause="deployment regression",
            confidence=0.9,
            next_checks=[],
        )
    )
    db.commit()

    built = build_ticket_request(
        db,
        incident_id=incident.id,
        event="update",
        settings=settings(ticket_incident_base_url="https://ops.example.invalid/base/"),
    )

    assert built.failed_checks == ("a-health", "z-health")
    assert built.deployment is not None
    assert built.deployment.version == "v2"
    assert built.deployment.commit == "new"
    assert built.deployment.source == "ci"
    assert built.investigation_hypothesis == "deployment regression"
    assert built.incident_url == f"https://ops.example.invalid/base/incidents/{incident.id}"
    assert built.idempotency_key == hashlib.sha256(
        f"smoke-fingerprint:{latest_deploy.id}".encode("utf-8")
    ).hexdigest()
    assert "do-not-copy" not in built.summary


def test_request_assembly_does_not_wait_for_ai(db) -> None:
    from app.models import Incident, Service
    from app.schemas.enums import Severity
    from app.services.alerting import build_ticket_request

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status="open",
        started_at=BASE,
        rule_id="smoke_check_failed",
        occurrence_count=1,
        last_detected_at=BASE,
        fingerprint="without-deploy",
    )
    db.add(incident)
    db.commit()

    built = build_ticket_request(
        db, incident_id=incident.id, event="create", settings=settings()
    )

    assert built.investigation_hypothesis is None
    assert built.deployment is None
    assert built.failed_checks == ()
    assert built.incident_url == f"/api/v1/incidents/{incident.id}"


def test_ticket_summary_names_the_internal_error_reason(db) -> None:
    """A broken prober must be visible in the ticket, not just in the logs."""

    from app.models import Incident, IncidentEvidence, MetricPoint, Service
    from app.schemas.enums import Severity
    from app.services.alerting import build_ticket_request

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status="open",
        started_at=BASE,
        rule_id="smoke_check_failed",
        occurrence_count=1,
        last_detected_at=BASE,
        fingerprint="internal-error-fingerprint",
    )
    db.add(incident)
    db.flush()
    point = MetricPoint(
        service_id=service.id,
        metric_name="smoke_check_failed",
        value=1,
        unit="boolean",
        recorded_at=BASE,
        labels={"check": "api-health", "reason": "internal_error"},
    )
    db.add(point)
    db.flush()
    db.add(IncidentEvidence(incident_id=incident.id, metric_point_id=point.id))
    db.commit()

    built = build_ticket_request(
        db, incident_id=incident.id, event="create", settings=settings()
    )

    assert built.failed_checks == ("api-health",)
    assert "failure_reasons=internal_error" in built.summary
    assert built.idempotency_key == hashlib.sha256(
        b"internal-error-fingerprint:none"
    ).hexdigest()

def test_ticket_summary_lists_normal_failure_reasons(db) -> None:
    from app.models import Incident, IncidentEvidence, MetricPoint, Service
    from app.schemas.enums import Severity
    from app.services.alerting import build_ticket_request

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status="open",
        started_at=BASE,
        rule_id="smoke_check_failed",
        occurrence_count=1,
        last_detected_at=BASE,
        fingerprint="normal-failure-fingerprint",
    )
    db.add(incident)
    db.flush()
    points = [
        MetricPoint(
            service_id=service.id,
            metric_name="smoke_check_failed",
            value=1,
            unit="boolean",
            recorded_at=BASE,
            labels={"check": "api-health", "reason": "timeout"},
        ),
        MetricPoint(
            service_id=service.id,
            metric_name="smoke_check_failed",
            value=1,
            unit="boolean",
            recorded_at=BASE,
            labels={"check": "api-page", "reason": "timeout"},
        ),
    ]
    db.add_all(points)
    db.flush()
    db.add_all(
        [IncidentEvidence(incident_id=incident.id, metric_point_id=p.id) for p in points]
    )
    db.commit()

    built = build_ticket_request(
        db, incident_id=incident.id, event="create", settings=settings()
    )

    assert built.failed_checks == ("api-health", "api-page")
    assert "failure_reasons=timeout" in built.summary
    # The reasons are deduplicated.
    assert built.summary.count("timeout") == 1

def test_ticket_summary_ignores_unknown_failure_reason_labels(db) -> None:
    """An ingest client must not be able to inject free text into a ticket."""

    from app.models import Incident, IncidentEvidence, MetricPoint, Service
    from app.schemas.enums import Severity
    from app.services.alerting import build_ticket_request

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status="open",
        started_at=BASE,
        rule_id="smoke_check_failed",
        occurrence_count=1,
        last_detected_at=BASE,
        fingerprint="unknown-reason-fingerprint",
    )
    db.add(incident)
    db.flush()
    point = MetricPoint(
        service_id=service.id,
        metric_name="smoke_check_failed",
        value=1,
        unit="boolean",
        recorded_at=BASE,
        labels={"check": "api-health", "reason": "https://evil.invalid/?token=leak"},
    )
    db.add(point)
    db.flush()
    db.add(IncidentEvidence(incident_id=incident.id, metric_point_id=point.id))
    db.commit()

    built = build_ticket_request(
        db, incident_id=incident.id, event="create", settings=settings()
    )

    assert "evil.invalid" not in built.summary
    assert "token=leak" not in built.summary

def test_success_persists_non_null_ticket_fields_and_preserves_existing(db, monkeypatch) -> None:
    from app.models import Incident, Service
    from app.providers.tickets import TicketResult
    from app.schemas.enums import Severity
    from app.services import alerting

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status="open",
        started_at=BASE,
        rule_id="smoke_check_failed",
        occurrence_count=1,
        last_detected_at=BASE,
        fingerprint="persist-ticket",
        ticket_id="existing-id",
        ticket_url="https://tickets.invalid/existing",
    )
    db.add(incident)
    db.commit()

    class Provider:
        name = "webhook"

        def submit(self, value):
            return TicketResult(provider="webhook", ticket_id=None, ticket_url="https://tickets.invalid/new")

    monkeypatch.setattr(alerting, "get_ticket_provider", lambda value: Provider())

    result = alerting.send_ticket(
        settings(ticket_provider="webhook", ticket_webhook_url="https://unused.invalid"),
        incident.id,
        event="update",
        session=db,
    )

    db.expire_all()
    stored = db.get(Incident, incident.id)
    assert result is not None
    assert stored.ticket_id == "existing-id"
    assert stored.ticket_url == "https://tickets.invalid/new"


def test_ticket_failure_is_best_effort(db, monkeypatch, caplog) -> None:
    from app.models import Incident, Service
    from app.providers.tickets import TicketProviderTimeoutError
    from app.schemas.enums import Severity
    from app.services import alerting

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status="open",
        started_at=BASE,
        rule_id="smoke_check_failed",
        occurrence_count=1,
        last_detected_at=BASE,
        fingerprint="failed-ticket",
    )
    db.add(incident)
    db.commit()

    class Provider:
        name = "webhook"

        def submit(self, value):
            raise TicketProviderTimeoutError("safe message")

    warnings = []
    monkeypatch.setattr(alerting, "get_ticket_provider", lambda value: Provider())
    monkeypatch.setattr(
        alerting.logger,
        "warning",
        lambda message, *args, **kwargs: warnings.append((message, args)),
    )

    assert alerting.send_ticket(settings(), incident.id, event="create", session=db) is None
    assert warnings == [
        (
            "Ticket delivery failed incident_id=%s code=%s",
            (incident.id, "TICKET_TIMEOUT"),
        )
    ]
    assert "safe message" not in repr(warnings)


def test_detection_create_then_repeat_update_ticket_without_duplicate_alert(db, monkeypatch) -> None:
    from app.core.config import get_settings
    from app.models import MetricPoint, Service
    from app.schemas.detection import DetectionRunRequest
    from app.services import alerting, detection

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    db.add_all(
        [
            MetricPoint(
                service_id=service.id,
                metric_name="http_requests_total",
                value=1,
                unit="count",
                recorded_at=BASE,
                labels={"status_class": "5xx"},
            )
            for _ in range(20)
        ]
    )
    db.commit()
    calls = []
    monkeypatch.setattr(
        alerting,
        "send_telegram",
        lambda *args, **kwargs: calls.append("telegram") or True,
    )
    monkeypatch.setattr(
        alerting,
        "send_webhook",
        lambda *args, **kwargs: calls.append("webhook") or True,
    )
    monkeypatch.setattr(
        alerting,
        "send_ticket",
        lambda settings, incident_id, *, event, **kwargs: calls.append((event, incident_id)),
    )
    monkeypatch.setattr(get_settings(), "ticket_provider", "webhook")
    payload = DetectionRunRequest.model_validate(
        {"from": BASE.replace(minute=0), "to": BASE.replace(minute=5)}
    )

    first = detection.run_detection(db, payload)
    db.add(
        MetricPoint(
            service_id=service.id,
            metric_name="http_requests_total",
            value=1,
            unit="count",
            recorded_at=BASE.replace(minute=1),
            labels={"status_class": "5xx"},
        )
    )
    db.commit()
    second = detection.run_detection(db, payload)

    incident_id = next(item.incident_id for item in first.results if item.action == "created")
    assert calls == [
        "telegram",
        "webhook",
        ("create", incident_id),
        ("update", incident_id),
    ]
    assert second.incidents_created == 0
    assert second.incidents_updated == 1


def test_manual_resolve_sends_ticket_after_existing_alert(db, monkeypatch) -> None:
    from app.models import Incident, Service
    from app.schemas.enums import Severity
    from app.schemas.incidents import IncidentActionIn
    from app.services import alerting, incidents

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status="open",
        started_at=BASE.replace(year=2025),
        rule_id="smoke_check_failed",
        occurrence_count=1,
        last_detected_at=BASE.replace(year=2025),
        fingerprint="manual-resolve",
    )
    db.add(incident)
    db.commit()
    calls = []
    monkeypatch.setattr(
        alerting,
        "send_telegram",
        lambda *args, **kwargs: calls.append("telegram") or True,
    )
    monkeypatch.setattr(
        alerting,
        "send_webhook",
        lambda *args, **kwargs: calls.append("webhook") or True,
    )
    monkeypatch.setattr(
        alerting,
        "send_ticket",
        lambda settings, incident_id, *, event, **kwargs: calls.append(event),
    )

    incidents.resolve_incident(db, incident.id, IncidentActionIn(actor="operator"))

    assert calls == ["telegram", "webhook", "resolve"]


def _run_smoke_ticket_flow(db, tmp_path, monkeypatch, *, deployment_at_creation):
    from app.models import DeploymentEvent, MetricPoint, Service
    from app.schemas.detection import DetectionRunRequest
    from app.services import alerting, detection

    registry = tmp_path / "services.yaml"
    registry.write_text(
        """services:
  - name: checkout-api
    environment: demo
    type: api
    tier: critical
    owner: test
    base_url: https://example.invalid
    checks:
      - name: health
        path: /health
        expect_json: {status: ok}
""",
        encoding="utf-8",
    )
    smoke_settings = settings(smoke_registry_path=str(registry))
    monkeypatch.setattr(detection, "get_settings", lambda: smoke_settings)
    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    deployment = None
    if deployment_at_creation is not None:
        deployment = DeploymentEvent(
            service_id=service.id,
            version="deployment-a",
            environment="demo",
            deployed_at=deployment_at_creation,
            metadata_={},
        )
        db.add(deployment)
    db.add_all(
        [
            MetricPoint(
                service_id=service.id,
                metric_name="smoke_check_failed",
                value=1,
                unit="boolean",
                recorded_at=SMOKE_BASE + timedelta(seconds=offset),
                labels={"check": "health", "reason": "bad_status"},
            )
            for offset in (0, 60)
        ]
    )
    db.commit()
    first = detection.run_detection(
        db,
        DetectionRunRequest.model_validate(
            {"from": SMOKE_BASE, "to": SMOKE_BASE + timedelta(seconds=60)}
        ),
    )
    incident_id = next(
        item.incident_id
        for item in first.results
        if item.rule == detection.RULE_SMOKE_CHECK
    )
    assert incident_id is not None
    created = alerting.build_ticket_request(
        db, incident_id=incident_id, event="create", settings=smoke_settings
    )
    return smoke_settings, service, deployment, incident_id, created


def test_smoke_direct_correlation_default_skips_late_deployment(db) -> None:
    from app.models import DeploymentEvent, Incident, IncidentEvidence, Service
    from app.schemas.enums import Severity
    from app.services import correlation, detection

    service = Service(name="checkout-api", environment="demo")
    db.add(service)
    db.flush()
    incident = Incident(
        service_id=service.id,
        title="Smoke check failed",
        severity=Severity.ERROR,
        status="open",
        started_at=SMOKE_BASE,
        rule_id=detection.RULE_SMOKE_CHECK,
        occurrence_count=1,
        last_detected_at=SMOKE_BASE,
        fingerprint="direct-smoke-correlation",
    )
    late_deployment = DeploymentEvent(
        service_id=service.id,
        version="late-deployment",
        environment="demo",
        deployed_at=SMOKE_BASE - timedelta(minutes=1),
        metadata_={},
    )
    db.add_all([incident, late_deployment])
    db.commit()

    correlation.correlate_evidence(
        db,
        service=service,
        incident=incident,
        rule_id=detection.RULE_SMOKE_CHECK,
        window_start=SMOKE_BASE,
        window_end=SMOKE_BASE + timedelta(minutes=2),
        peak_at=SMOKE_BASE,
        settings=settings(),
    )

    linked_deployments = list(
        db.scalars(
            select(IncidentEvidence.deployment_event_id).where(
                IncidentEvidence.incident_id == incident.id,
                IncidentEvidence.deployment_event_id.is_not(None),
            )
        )
    )
    assert linked_deployments == []


def test_smoke_ticket_identity_keeps_creation_deployment_after_late_backfill(
    db, tmp_path, monkeypatch
) -> None:
    from app.models import DeploymentEvent, IncidentEvidence, MetricPoint
    from app.schemas.detection import DetectionRunRequest
    from app.schemas.incidents import IncidentActionIn
    from app.services import alerting, detection, incidents

    smoke_settings, service, deployment_a, incident_id, created = (
        _run_smoke_ticket_flow(
            db,
            tmp_path,
            monkeypatch,
            deployment_at_creation=SMOKE_BASE - timedelta(minutes=5),
        )
    )
    deployment_b = DeploymentEvent(
        service_id=service.id,
        version="deployment-b",
        environment="demo",
        deployed_at=SMOKE_BASE - timedelta(minutes=1),
        metadata_={},
    )
    db.add_all(
        [
            deployment_b,
            MetricPoint(
                service_id=service.id,
                metric_name="smoke_check_failed",
                value=1,
                unit="boolean",
                recorded_at=SMOKE_BASE + timedelta(minutes=2),
                labels={"check": "health", "reason": "bad_status"},
            ),
        ]
    )
    db.commit()

    detection.run_detection(
        db,
        DetectionRunRequest.model_validate(
            {"from": SMOKE_BASE, "to": SMOKE_BASE + timedelta(minutes=2)}
        ),
    )
    updated = alerting.build_ticket_request(
        db, incident_id=incident_id, event="update", settings=smoke_settings
    )
    linked_deployments = set(
        db.scalars(
            select(IncidentEvidence.deployment_event_id).where(
                IncidentEvidence.incident_id == incident_id,
                IncidentEvidence.deployment_event_id.is_not(None),
            )
        )
    )
    incidents.resolve_incident(db, incident_id, IncidentActionIn(actor="operator"))
    resolved = alerting.build_ticket_request(
        db, incident_id=incident_id, event="resolve", settings=smoke_settings
    )

    assert deployment_a is not None
    assert created.deployment is not None
    assert created.deployment.version == "deployment-a"
    assert linked_deployments == {deployment_a.id}
    assert deployment_b.id not in linked_deployments
    assert updated.deployment == created.deployment
    assert resolved.deployment == created.deployment
    assert updated.idempotency_key == created.idempotency_key
    assert resolved.idempotency_key == created.idempotency_key


def test_smoke_ticket_identity_keeps_none_when_deployment_arrives_late(
    db, tmp_path, monkeypatch
) -> None:
    from app.models import DeploymentEvent, IncidentEvidence, MetricPoint
    from app.schemas.detection import DetectionRunRequest
    from app.schemas.incidents import IncidentActionIn
    from app.services import alerting, detection, incidents

    smoke_settings, service, _, incident_id, created = _run_smoke_ticket_flow(
        db, tmp_path, monkeypatch, deployment_at_creation=None
    )
    late_deployment = DeploymentEvent(
        service_id=service.id,
        version="late-deployment",
        environment="demo",
        deployed_at=SMOKE_BASE - timedelta(minutes=1),
        metadata_={},
    )
    db.add_all(
        [
            late_deployment,
            MetricPoint(
                service_id=service.id,
                metric_name="smoke_check_failed",
                value=1,
                unit="boolean",
                recorded_at=SMOKE_BASE + timedelta(minutes=2),
                labels={"check": "health", "reason": "bad_status"},
            ),
        ]
    )
    db.commit()

    detection.run_detection(
        db,
        DetectionRunRequest.model_validate(
            {"from": SMOKE_BASE, "to": SMOKE_BASE + timedelta(minutes=2)}
        ),
    )
    updated = alerting.build_ticket_request(
        db, incident_id=incident_id, event="update", settings=smoke_settings
    )
    linked_deployments = list(
        db.scalars(
            select(IncidentEvidence.deployment_event_id).where(
                IncidentEvidence.incident_id == incident_id,
                IncidentEvidence.deployment_event_id.is_not(None),
            )
        )
    )
    incidents.resolve_incident(db, incident_id, IncidentActionIn(actor="operator"))
    resolved = alerting.build_ticket_request(
        db, incident_id=incident_id, event="resolve", settings=smoke_settings
    )

    from app.models import Incident

    incident = db.get(Incident, incident_id)
    assert incident is not None
    expected = hashlib.sha256(
        f"{incident.fingerprint}:none".encode("utf-8")
    ).hexdigest()
    assert created.deployment is None
    assert linked_deployments == []
    assert updated.deployment is None
    assert resolved.deployment is None
    assert updated.idempotency_key == created.idempotency_key
    assert resolved.idempotency_key == created.idempotency_key
    assert created.idempotency_key == expected
