"""New rules: latency_spike + deploy_regression (B)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models import DeploymentEvent, MetricPoint, Service
from app.schemas.detection import DetectionRunRequest
from app.services import detection

BASE = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)
WINDOW = 300


def make_service(db, name: str = "checkout-api", environment: str = "demo"):
    service = Service(name=name, environment=environment)
    db.add(service)
    db.flush()
    return service


def add_durations(db, service, values: list[float]):
    cursor = BASE + timedelta(seconds=10)
    points = []
    for value in values:
        points.append(
            MetricPoint(
                service_id=service.id,
                metric_name="http_request_duration_ms",
                value=value,
                unit="ms",
                recorded_at=cursor,
                labels={"route": "/api/checkout"},
            )
        )
        cursor += timedelta(seconds=1)
    db.add_all(points)
    db.flush()


def add_http_requests(db, service, *, ok: int, errors: int, start=None):
    cursor = start or BASE + timedelta(seconds=10)
    points = []
    for status_class, count in (("2xx", ok), ("5xx", errors)):
        for _ in range(count):
            points.append(
                MetricPoint(
                    service_id=service.id,
                    metric_name="http_requests_total",
                    value=1.0,
                    unit="count",
                    recorded_at=cursor,
                    labels={
                        "route": "/api/checkout",
                        "method": "GET",
                        "status_class": status_class,
                    },
                )
            )
            cursor += timedelta(seconds=1)
    db.add_all(points)
    db.flush()


def run(db, **overrides):
    payload = DetectionRunRequest(
        **{"from": BASE, "to": BASE + timedelta(seconds=WINDOW), **overrides}
    )
    return detection.run_detection(db, payload)


def result_for(response, rule: str):
    matches = [item for item in response.results if item.rule == rule]
    assert len(matches) == 1, matches
    return matches[0]


def test_latency_spike_triggers(db):
    service = make_service(db)
    # 20 samples, p95 = 1900ms > 1000ms threshold.
    add_durations(db, service, [100.0] * 18 + [1900.0, 2000.0])
    response = run(db)
    item = result_for(response, "latency_spike")
    assert item.triggered is True
    assert item.action == "created"
    assert item.incident_id is not None


def test_latency_spike_not_triggered_when_fast(db):
    service = make_service(db)
    add_durations(db, service, [100.0] * 20)
    response = run(db)
    item = result_for(response, "latency_spike")
    assert item.triggered is False
    assert item.action == "not_triggered"


def test_latency_spike_insufficient_sample(db):
    service = make_service(db)
    add_durations(db, service, [5000.0] * 5)
    response = run(db)
    item = result_for(response, "latency_spike")
    assert item.triggered is False
    assert item.action == "insufficient_sample"


def test_deploy_regression_triggers(db):
    service = make_service(db)
    db.add(
        DeploymentEvent(
            service_id=service.id,
            environment=service.environment,
            version="v2.0.0",
            deployed_at=BASE + timedelta(seconds=60),
            metadata_={},
        )
    )
    db.flush()
    # 20 requests after deploy, 4 errors = 0.20 > 0.05 threshold.
    add_http_requests(
        db, service, ok=16, errors=4, start=BASE + timedelta(seconds=120)
    )
    response = run(db)
    item = result_for(response, "deploy_regression")
    assert item.triggered is True
    assert item.action == "created"


def test_deploy_regression_no_deploy_no_incident(db):
    service = make_service(db)
    add_http_requests(
        db, service, ok=10, errors=10, start=BASE + timedelta(seconds=10)
    )
    response = run(db)
    item = result_for(response, "deploy_regression")
    assert item.triggered is False
    assert item.action == "insufficient_sample"


def test_deploy_regression_low_error_after_deploy(db):
    service = make_service(db)
    db.add(
        DeploymentEvent(
            service_id=service.id,
            environment=service.environment,
            version="v2.0.1",
            deployed_at=BASE + timedelta(seconds=60),
            metadata_={},
        )
    )
    db.flush()
    add_http_requests(
        db, service, ok=20, errors=0, start=BASE + timedelta(seconds=120)
    )
    response = run(db)
    item = result_for(response, "deploy_regression")
    assert item.triggered is False
    assert item.action == "not_triggered"


def test_alerting_never_raises_without_config(db, monkeypatch):
    from app.core.config import get_settings
    from app.services import alerting

    settings = get_settings()
    # The alert destinations come from the ambient environment, which may be
    # configured on a developer machine. This test asserts the *unconfigured*
    # behaviour, so it must control the settings itself.
    monkeypatch.setattr(settings, "alert_telegram_bot_token", None)
    monkeypatch.setattr(settings, "alert_telegram_chat_id", None)
    monkeypatch.setattr(settings, "alert_webhook_url", None)
    # No token/chat/webhook configured -> returns False, no raise.
    assert (
        alerting.send_telegram(settings, text="hello") is False
    )
    assert (
        alerting.send_webhook(settings, payload={"event": "x"}) is False
    )


def test_exporter_python_client_no_server():
    import sys
    from pathlib import Path

    candidate = (
        Path(__file__).resolve().parent.parent.parent
        / "packages"
        / "investigator-client-py"
        / "investigator_client.py"
    )
    if not candidate.exists():
        candidate = Path("/app/packages/investigator-client-py/investigator_client.py")
    if not candidate.exists():
        pytest.skip("investigator client package not in image")
    sys.path.insert(0, str(candidate.parent))
    from investigator_client import InvestigatorClient

    client = InvestigatorClient(
        "http://127.0.0.1:1", timeout=0.2, enabled=True
    )
    # Connection refused -> {} instead of raising.
    assert client.log_error("svc", "demo", "boom") == {}
    assert (
        client.metric("svc", "demo", "db_pool_used", 1.0, "connections") == {}
    )
    assert client.deployment("svc", "demo", "v1") == {}
    disabled = InvestigatorClient("http://127.0.0.1:1", enabled=False)
    assert disabled.detect() == {}
