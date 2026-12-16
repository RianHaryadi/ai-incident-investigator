from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.api.v1.endpoints import smoke
from app.core.config import get_settings
from app.models import MetricPoint
from app.schemas.detection import DetectionRunRequest
from app.services.detection import run_detection


@pytest.fixture
def monitored(monkeypatch, tmp_path):
    path = tmp_path / "services.yaml"
    path.write_text("""services:
  - name: inventaris-test
    environment: demo
    type: internal
    tier: critical
    owner: test
    base_url: http://inventaris-test
    checks:
      - name: login
        path: /admin/login
        expect_contains: Sign in
""")
    monkeypatch.setattr(get_settings(), "smoke_registry_path", str(path))
    real_client = httpx.Client
    status = {"code": 503}
    monkeypatch.setattr(smoke.httpx, "Client", lambda: real_client(transport=httpx.MockTransport(
        lambda request: httpx.Response(status["code"], text="Sign in" if status["code"] == 200 else "Unavailable")
    )))
    return status


def test_registered_checks_create_real_observations_and_one_incident(client, db, monitored):
    payload = {"service_name": "inventaris-test", "environment": "demo"}
    assert client.get("/api/v1/smoke/status").json()[0]["checks"][0]["passed"] is None
    for _ in range(2):
        response = client.post("/api/v1/smoke/run", json=payload)
        assert response.status_code == 200
        assert response.json()["checks"][0]["passed"] is False
        assert response.json()["checks"][0]["status_code"] == 503
    detection = run_detection(db, DetectionRunRequest(service_name="inventaris-test", environment="demo"))
    assert detection.incidents_created == 1
    assert any(item.rule == "smoke_check_failed" and item.triggered for item in detection.results)
    monitored["code"] = 200
    assert client.post("/api/v1/smoke/run", json=payload).json()["checks"][0]["passed"] is True
    assert client.get("/api/v1/smoke/status").json()[0]["checks"][0]["passed"] is True


def test_arbitrary_targets_and_urls_are_not_executable(client, monitored):
    assert client.post("/api/v1/smoke/run", json={"service_name": "http://169.254.169.254", "environment": "demo"}).status_code == 404
    assert client.post("/api/v1/smoke/run", json={"service_name": "inventaris-test", "environment": "demo", "url": "http://169.254.169.254"}).status_code == 422


def test_stale_observations_never_appear_healthy(client, db, monitored):
    monitored["code"] = 200
    assert client.post("/api/v1/smoke/run", json={"service_name": "inventaris-test", "environment": "demo"}).status_code == 200
    for point in db.scalars(select(MetricPoint)):
        point.recorded_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db.commit()
    result = client.get("/api/v1/smoke/status").json()[0]["checks"][0]
    assert result["passed"] is None and result["reason"] == "no_recent_observation"
