"""Service catalog endpoint tests."""

from __future__ import annotations

from tests.payloads import log_event, metric_point


def test_services_empty_initially(client) -> None:
    response = client.get("/api/v1/services")
    assert response.status_code == 200
    assert response.json() == []


def test_services_lists_name_and_environment(client) -> None:
    client.post(
        "/api/v1/telemetry/logs",
        json={"events": [log_event(service_name="checkout-api", environment="demo")]},
    )
    client.post(
        "/api/v1/telemetry/metrics",
        json={
            "points": [
                metric_point(service_name="payments-api", environment="production")
            ]
        },
    )

    response = client.get("/api/v1/services")
    assert response.status_code == 200
    body = response.json()
    assert [(item["name"], item["environment"]) for item in body] == [
        ("checkout-api", "demo"),
        ("payments-api", "production"),
    ]
    assert all(item["id"] and item["created_at"] for item in body)


def test_same_name_in_different_environments_is_distinct(client) -> None:
    for environment in ("demo", "staging"):
        response = client.post(
            "/api/v1/telemetry/logs",
            json={
                "events": [
                    log_event(environment=environment, message=f"event {environment}")
                ]
            },
        )
        assert response.status_code == 200

    body = client.get("/api/v1/services").json()
    assert [(item["name"], item["environment"]) for item in body] == [
        ("checkout-api", "demo"),
        ("checkout-api", "staging"),
    ]
