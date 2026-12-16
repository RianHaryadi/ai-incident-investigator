from datetime import datetime, timedelta, timezone
import hashlib
from http.cookies import SimpleCookie

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.main import create_app
from app.models import DashboardSession

ORIGIN = "https://dashboard.example"
CREDENTIALS = {"username": "demo-admin", "password": "test-dashboard-password-2026"}


@pytest.fixture
def dashboard(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "demo")
    monkeypatch.setattr(settings, "dashboard_basic_auth_user", CREDENTIALS["username"])
    monkeypatch.setattr(settings, "dashboard_basic_auth_password", CREDENTIALS["password"])
    monkeypatch.setattr(settings, "dashboard_public_url", ORIGIN)
    monkeypatch.setattr(settings, "dashboard_cookie_secure", None)
    with TestClient(create_app(), base_url=ORIGIN, follow_redirects=False) as client:
        yield client


def sign_in(client, origin=ORIGIN):
    return client.post("/auth/login", data=CREDENTIALS, headers={"Origin": origin})


def test_private_reads_reject_anonymous_and_legacy_credentials(dashboard):
    for headers, suffix in [({}, ""), ({"Authorization": "Basic ZGVtbzpkZW1v"}, ""), ({}, "?username=demo-admin&password=test-dashboard-password-2026")]:
        assert dashboard.get("/api/v1/incidents" + suffix, headers=headers).status_code == 401
    assert dashboard.get("/health/live").status_code == 200


def test_machine_operator_can_read_without_dashboard_cookie(dashboard, monkeypatch):
    monkeypatch.setattr(get_settings(), "operator_api_key", "test-operator-monitor-key")
    assert dashboard.get("/api/v1/telemetry/metrics", headers={"X-Operator-Key": "wrong"}).status_code == 401
    assert dashboard.get("/api/v1/telemetry/metrics", headers={"X-Operator-Key": "test-operator-monitor-key"}).status_code == 200


def test_cookie_grants_access_without_storing_raw_token(dashboard, db):
    response = sign_in(dashboard)
    assert response.status_code == 303
    assert response.headers["location"] == "/incidents"
    cookie = SimpleCookie(response.headers["set-cookie"])["investigator_session"]
    assert cookie["httponly"] and cookie["secure"]
    assert cookie["samesite"] == "strict" and cookie["path"] == "/"
    assert CREDENTIALS["password"] not in response.text
    stored = db.scalar(select(DashboardSession))
    assert stored.token_hash == hashlib.sha256(cookie.value.encode()).hexdigest()
    assert stored.token_hash != cookie.value
    assert dashboard.get("/api/v1/incidents").status_code == 200
    assert dashboard.get("/auth/check").status_code == 204


def test_bad_login_has_no_cookie_and_generic_error(dashboard):
    response = dashboard.post("/auth/login", data={**CREDENTIALS, "password": "wrong"}, headers={"Origin": ORIGIN})
    assert response.status_code == 303
    assert response.headers["location"] == "/login?error=invalid"
    assert "set-cookie" not in response.headers
    assert dashboard.get("/auth/check").status_code == 401


def test_logout_revokes_captured_cookie_and_is_repeatable(dashboard):
    sign_in(dashboard)
    cookie = dashboard.cookies.get("investigator_session")
    for _ in range(2):
        assert dashboard.post("/auth/logout", headers={"Origin": ORIGIN}).status_code == 303
    assert dashboard.get("/auth/check", headers={"Cookie": f"investigator_session={cookie}"}).status_code == 401


def test_expiry_and_password_change_revoke_sessions(dashboard, db, monkeypatch):
    sign_in(dashboard)
    stored = db.scalar(select(DashboardSession))
    stored.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    assert dashboard.get("/auth/check").status_code == 401
    sign_in(dashboard)
    monkeypatch.setattr(get_settings(), "dashboard_basic_auth_password", "new-test-password-2026")
    assert dashboard.get("/auth/check").status_code == 401


def test_cross_origin_posts_are_rejected(dashboard):
    assert sign_in(dashboard, "https://untrusted.example").status_code == 403
    assert dashboard.post("/auth/login", data=CREDENTIALS).status_code == 403
    sign_in(dashboard)
    assert dashboard.post("/auth/logout", headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert dashboard.post("/api/v1/detection/run", headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert dashboard.get("/auth/check").status_code == 204


def test_oversized_and_malformed_forms_are_rejected(dashboard):
    headers = {"Origin": ORIGIN, "Content-Type": "application/x-www-form-urlencoded"}
    assert dashboard.post("/auth/login", content="password=" + "x" * 4096, headers=headers).status_code == 413
    assert dashboard.post("/auth/login", content="a=1&b=2&c=3", headers=headers).status_code == 400


@pytest.mark.parametrize("url,override,secure", [
    ("http://localhost:18080", None, False),
    (ORIGIN, None, True),
    ("http://localhost:18080", True, True),
])
def test_cookie_security_follows_public_url(dashboard, monkeypatch, url, override, secure):
    monkeypatch.setattr(get_settings(), "dashboard_public_url", url)
    monkeypatch.setattr(get_settings(), "dashboard_cookie_secure", override)
    response = sign_in(dashboard, url)
    assert response.status_code == 303
    cookie = SimpleCookie(response.headers["set-cookie"])["investigator_session"]
    assert bool(cookie["secure"]) is secure


def test_missing_credentials_and_public_http_fail_closed(dashboard, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "dashboard_public_url", "http://dashboard.example")
    assert dashboard.get("/auth/check").status_code == 503
    monkeypatch.setattr(settings, "dashboard_public_url", ORIGIN)
    monkeypatch.setattr(settings, "dashboard_basic_auth_password", None)
    assert dashboard.get("/api/v1/incidents").status_code == 503
