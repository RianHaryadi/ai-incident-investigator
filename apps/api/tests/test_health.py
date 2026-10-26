from fastapi.testclient import TestClient

from app.main import create_app


def make_client() -> TestClient:
    return TestClient(create_app())


def test_health_live_returns_200_without_database() -> None:
    client = make_client()
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_request_id_is_generated_and_echoed() -> None:
    client = make_client()
    response = client.get("/health/live")
    assert response.headers["X-Request-ID"].startswith("req_")


def test_request_id_header_is_preserved() -> None:
    client = make_client()
    response = client.get("/health/live", headers={"X-Request-ID": "req_test_123"})
    assert response.headers["X-Request-ID"] == "req_test_123"


def test_unknown_route_uses_error_envelope() -> None:
    client = make_client()
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "NOT_FOUND"
    assert body["error"]["message"]
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
