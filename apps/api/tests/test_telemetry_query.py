"""Read-only telemetry queries: filters, pagination, deterministic order."""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from tests.payloads import log_event, metric_point

LOG_KEYS = {
    "id",
    "service_name",
    "environment",
    "severity",
    "message",
    "trace_id",
    "occurred_at",
    "attributes",
}
METRIC_KEYS = {
    "id",
    "service_name",
    "environment",
    "metric_name",
    "value",
    "unit",
    "recorded_at",
    "labels",
}


@pytest.fixture(autouse=True)
def _open_ingest(monkeypatch):
    """Seeding goes through ingest; keep the suite on the default (key off)."""

    monkeypatch.setattr(get_settings(), "ingest_api_key", None)


def _ingest_logs(client, events: list[dict]) -> None:
    response = client.post("/api/v1/telemetry/logs", json={"events": events})
    assert response.status_code == 200, response.text
    assert response.json()["rejected"] == 0


def _ingest_metrics(client, points: list[dict]) -> None:
    response = client.post("/api/v1/telemetry/metrics", json={"points": points})
    assert response.status_code == 200, response.text
    assert response.json()["rejected"] == 0


def test_log_query_shape_order_and_total(client) -> None:
    _ingest_logs(
        client,
        [
            log_event(message="oldest", occurred_at="2026-10-23T01:00:00Z"),
            log_event(message="newest", occurred_at="2026-10-23T03:00:00Z"),
            log_event(
                service_name="payments-api",
                message="middle",
                occurred_at="2026-10-23T02:00:00Z",
            ),
        ],
    )

    response = client.get("/api/v1/telemetry/logs")

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"items", "total", "limit", "offset"}
    assert (body["total"], body["limit"], body["offset"]) == (3, 50, 0)
    assert [item["message"] for item in body["items"]] == [
        "newest",
        "middle",
        "oldest",
    ]
    assert all(set(item) == LOG_KEYS for item in body["items"])
    assert body["items"][0]["service_name"] == "checkout-api"
    assert body["items"][0]["severity"] == "error"


def test_log_query_order_is_deterministic_for_equal_timestamps(client) -> None:
    _ingest_logs(
        client,
        [
            log_event(message="twin-a", occurred_at="2026-10-23T01:00:00Z"),
            log_event(message="twin-b", occurred_at="2026-10-23T01:00:00Z"),
            log_event(message="twin-c", occurred_at="2026-10-23T01:00:00Z"),
        ],
    )

    first = client.get("/api/v1/telemetry/logs").json()
    second = client.get("/api/v1/telemetry/logs").json()

    ids = [item["id"] for item in first["items"]]
    assert first == second
    assert ids == sorted(ids, reverse=True), "expected id DESC tie-break"


def test_log_query_filters(client) -> None:
    _ingest_logs(
        client,
        [
            log_event(
                message="checkout error",
                occurred_at="2026-10-23T01:00:00Z",
                severity="error",
            ),
            log_event(
                message="checkout info",
                occurred_at="2026-10-23T01:01:00Z",
                severity="info",
            ),
            log_event(
                service_name="payments-api",
                environment="staging",
                message="payments error",
                occurred_at="2026-10-23T01:02:00Z",
                severity="error",
                trace_id="trace-other",
            ),
        ],
    )

    by_service = client.get(
        "/api/v1/telemetry/logs", params={"service_name": "payments-api"}
    ).json()
    assert by_service["total"] == 1
    assert by_service["items"][0]["message"] == "payments error"

    by_env = client.get("/api/v1/telemetry/logs", params={"environment": "staging"}).json()
    assert by_env["total"] == 1

    by_severity = client.get(
        "/api/v1/telemetry/logs", params={"severity": "error"}
    ).json()
    assert by_severity["total"] == 2

    by_trace = client.get(
        "/api/v1/telemetry/logs", params={"trace_id": "trace-other"}
    ).json()
    assert by_trace["total"] == 1

    combined = client.get(
        "/api/v1/telemetry/logs",
        params={"service_name": "checkout-api", "environment": "test", "severity": "info"},
    ).json()
    assert combined["total"] == 1
    assert combined["items"][0]["message"] == "checkout info"


def test_log_query_time_range_is_inclusive(client) -> None:
    _ingest_logs(
        client,
        [
            log_event(message="before", occurred_at="2026-10-23T01:00:00Z"),
            log_event(message="inside", occurred_at="2026-10-23T02:00:00Z"),
            log_event(message="after", occurred_at="2026-10-23T03:00:00Z"),
        ],
    )

    window = client.get(
        "/api/v1/telemetry/logs",
        params={"from": "2026-10-23T01:00:00Z", "to": "2026-10-23T02:00:00Z"},
    ).json()
    assert window["total"] == 2
    assert {item["message"] for item in window["items"]} == {"before", "inside"}


def test_log_query_rejects_inverted_and_naive_time_range(client) -> None:
    inverted = client.get(
        "/api/v1/telemetry/logs",
        params={"from": "2026-10-23T03:00:00Z", "to": "2026-10-23T01:00:00Z"},
    )
    assert inverted.status_code == 422, inverted.text
    assert inverted.json()["error"]["code"] == "TELEMETRY_INVALID_TIME_RANGE"

    naive = client.get(
        "/api/v1/telemetry/logs", params={"from": "2026-10-23T01:00:00"}
    )
    assert naive.status_code == 422, naive.text
    assert naive.json()["error"]["code"] == "VALIDATION_ERROR"


def test_log_query_pagination_is_bounded(client) -> None:
    _ingest_logs(
        client,
        [
            log_event(message=f"event-{index}", occurred_at=f"2026-10-23T01:0{index}:00Z")
            for index in range(3)
        ],
    )

    page = client.get("/api/v1/telemetry/logs", params={"limit": 1, "offset": 1})
    assert page.status_code == 200, page.text
    body = page.json()
    assert (body["total"], body["limit"], body["offset"]) == (3, 1, 1)
    assert len(body["items"]) == 1
    # Newest first: index 2 -> offset 1 -> index 1.
    assert body["items"][0]["message"] == "event-1"

    for params in (
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ):
        response = client.get("/api/v1/telemetry/logs", params=params)
        assert response.status_code == 422, f"{params} -> {response.text}"
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_metric_query_filters_order_and_pagination(client) -> None:
    _ingest_metrics(
        client,
        [
            metric_point(metric_name="db_pool_used", value=1.0, recorded_at="2026-10-23T01:00:00Z"),
            metric_point(metric_name="db_pool_used", value=2.0, recorded_at="2026-10-23T02:00:00Z"),
            metric_point(
                service_name="payments-api",
                metric_name="http_request_duration_ms",
                value=3.0,
                recorded_at="2026-10-23T03:00:00Z",
            ),
        ],
    )

    response = client.get("/api/v1/telemetry/metrics")

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"items", "total", "limit", "offset"}
    assert body["total"] == 3
    assert all(set(item) == METRIC_KEYS for item in body["items"])
    assert [item["value"] for item in body["items"]] == [3.0, 2.0, 1.0]

    by_name = client.get(
        "/api/v1/telemetry/metrics", params={"metric_name": "db_pool_used"}
    ).json()
    assert by_name["total"] == 2

    by_service = client.get(
        "/api/v1/telemetry/metrics", params={"service_name": "payments-api"}
    ).json()
    assert by_service["total"] == 1

    window = client.get(
        "/api/v1/telemetry/metrics",
        params={
            "metric_name": "db_pool_used",
            "from": "2026-10-23T02:00:00Z",
            "to": "2026-10-23T02:00:00Z",
        },
    ).json()
    assert window["total"] == 1
    assert window["items"][0]["value"] == 2.0

    page = client.get(
        "/api/v1/telemetry/metrics", params={"limit": 1, "offset": 1}
    ).json()
    assert (page["total"], len(page["items"])) == (3, 1)
    assert page["items"][0]["value"] == 2.0


def test_queries_are_read_only(client) -> None:
    _ingest_logs(client, [log_event()])
    _ingest_metrics(client, [metric_point()])

    before = (
        client.get("/api/v1/telemetry/logs").json()["total"],
        client.get("/api/v1/telemetry/metrics").json()["total"],
    )
    for _ in range(3):
        client.get("/api/v1/telemetry/logs", params={"limit": 50})
    after = (
        client.get("/api/v1/telemetry/logs").json()["total"],
        client.get("/api/v1/telemetry/metrics").json()["total"],
    )

    assert before == after == (1, 1)
