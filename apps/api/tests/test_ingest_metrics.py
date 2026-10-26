"""Metric ingestion: flexible metric names, strict unit/name and payload rules."""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import MetricPoint, Service
from tests.payloads import log_event, metric_point


def test_unknown_metric_name_is_accepted(client, db) -> None:
    """Metric names are not validated against the frozen taxonomy."""

    response = client.post(
        "/api/v1/telemetry/metrics",
        json={
            "points": [
                metric_point(
                    metric_name="checkout_orders_created_total",
                    unit="count",
                    value=42.0,
                )
            ]
        },
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 1, "rejected": 0, "errors": []}

    db.rollback()
    point = db.scalars(select(MetricPoint)).one()
    assert point.metric_name == "checkout_orders_created_total"
    assert point.unit == "count"
    assert point.value == 42.0
    assert point.recorded_at.utcoffset().total_seconds() == 0


def test_partial_accept_with_blank_unit(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/metrics",
        json={
            "points": [
                metric_point(value=1.0),
                metric_point(metric_name="bad_unit", unit="   "),
            ]
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["accepted"], body["rejected"]) == (1, 1)
    assert body["errors"][0]["index"] == 1
    assert "unit" in body["errors"][0]["reason"]

    db.rollback()
    assert db.scalar(select(func.count()).select_from(MetricPoint)) == 1


def test_blank_metric_name_is_rejected(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/metrics",
        json={"points": [metric_point(metric_name="  ")]},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "ALL_ITEMS_REJECTED"
    db.rollback()
    assert db.scalar(select(func.count()).select_from(MetricPoint)) == 0


def test_naive_recorded_at_is_rejected(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/metrics",
        json={
            "points": [
                metric_point(metric_name="ok_metric"),
                metric_point(metric_name="naive_metric", recorded_at="2026-10-23T01:32:00"),
            ]
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["accepted"], body["rejected"]) == (1, 1)
    assert "timezone-aware" in body["errors"][0]["reason"]

    db.rollback()
    names = db.scalars(select(MetricPoint.metric_name)).all()
    assert names == ["ok_metric"]


def test_labels_must_be_a_json_object(client, db) -> None:
    response = client.post(
        "/api/v1/telemetry/metrics",
        json={"points": [metric_point(labels="route=/x")]},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "ALL_ITEMS_REJECTED"


def test_metric_batch_over_limit_is_rejected(client, db, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "telemetry_batch_max", 2)

    response = client.post(
        "/api/v1/telemetry/metrics",
        json={"points": [metric_point() for _ in range(3)]},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "BATCH_TOO_LARGE"
    db.rollback()
    assert db.scalar(select(func.count()).select_from(MetricPoint)) == 0


def test_metrics_share_service_row_with_logs(client, db) -> None:
    log_response = client.post(
        "/api/v1/telemetry/logs", json={"events": [log_event()]}
    )
    assert log_response.status_code == 200, log_response.text
    metric_response = client.post(
        "/api/v1/telemetry/metrics", json={"points": [metric_point()]}
    )
    assert metric_response.status_code == 200, metric_response.text

    db.rollback()
    assert db.scalar(select(func.count()).select_from(Service)) == 1
