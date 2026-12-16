"""Smoke-runner heartbeat monitoring in the detection scheduler."""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from scripts import run_scheduler


def test_scheduler_defaults_poll_every_minute_without_narrowing_detection_window(
    monkeypatch,
) -> None:
    monkeypatch.delenv("SCHEDULER_INTERVAL_SECONDS", raising=False)
    monkeypatch.delenv("SCHEDULER_WINDOW_SECONDS", raising=False)

    assert run_scheduler.INTERVAL == 60
    assert run_scheduler.WINDOW == 300


class Response:
    def __init__(self, payload: dict) -> None:
        self._body = io.BytesIO(json.dumps(payload).encode())

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        pass

    def read(self) -> bytes:
        return self._body.read()


def test_missing_heartbeat_alerts_once(monkeypatch) -> None:
    monkeypatch.setattr(run_scheduler, "OPERATOR_KEY", "test-scheduler-operator")
    requests = []
    alerts = []
    started = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    now = {"value": started}

    def open_request(request, timeout):
        requests.append((request, timeout))
        return Response({"items": [], "total": 0, "limit": 1, "offset": 0})

    monkeypatch.setattr(run_scheduler.urllib.request, "urlopen", open_request)
    monkeypatch.setattr(
        "app.services.alerting.send_telegram",
        lambda settings, *, text: alerts.append(text) or True,
    )
    monitor = run_scheduler.HeartbeatMonitor(
        SimpleNamespace(smoke_heartbeat_stale_seconds=900),
        now=lambda: now["value"],
    )

    # Past the start-up grace: the heartbeat really is missing.
    now["value"] = started + timedelta(seconds=901)
    monitor.check()
    monitor.check()

    assert len(requests) == 2
    assert requests[0][0].full_url.endswith(
        "/api/v1/telemetry/metrics?metric_name=smoke_runner_heartbeat&limit=1"
    )
    assert requests[0][0].get_header("X-operator-key") == "test-scheduler-operator"
    assert alerts == [
        "[investigator] smoke runner heartbeat missing; probes may have stopped"
    ]


def test_stale_alert_recovers_and_can_alert_again(monkeypatch) -> None:
    now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    clock = {"value": now}
    stale = (now - timedelta(seconds=901)).isoformat()
    fresh = now.isoformat()
    payloads = iter(
        [
            {"items": [{"recorded_at": stale}], "total": 1, "limit": 1, "offset": 0},
            {"items": [{"recorded_at": fresh}], "total": 1, "limit": 1, "offset": 0},
            {"items": [], "total": 0, "limit": 1, "offset": 0},
        ]
    )
    alerts = []
    monkeypatch.setattr(
        run_scheduler.urllib.request,
        "urlopen",
        lambda request, timeout: Response(next(payloads)),
    )
    monkeypatch.setattr(
        "app.services.alerting.send_telegram",
        lambda settings, *, text: alerts.append(text) or True,
    )
    monitor = run_scheduler.HeartbeatMonitor(
        SimpleNamespace(smoke_heartbeat_stale_seconds=900),
        now=lambda: clock["value"],
    )

    monitor.check()
    monitor.check()
    # Past the start-up grace, so a vanished heartbeat is alert-worthy again.
    clock["value"] = now + timedelta(seconds=901)
    monitor.check()

    assert len(alerts) == 2
    assert "stale" in alerts[0]
    assert "missing" in alerts[1]


def test_missing_heartbeat_does_not_alert_during_the_startup_grace(
    monkeypatch,
) -> None:
    """At start-up the runner may not have posted a heartbeat yet."""

    started = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    now = {"value": started}
    alerts = []

    monkeypatch.setattr(
        run_scheduler.urllib.request,
        "urlopen",
        lambda request, timeout: Response(
            {"items": [], "total": 0, "limit": 1, "offset": 0}
        ),
    )
    monkeypatch.setattr(
        "app.services.alerting.send_telegram",
        lambda settings, *, text: alerts.append(text) or True,
    )
    monitor = run_scheduler.HeartbeatMonitor(
        SimpleNamespace(smoke_heartbeat_stale_seconds=900),
        now=lambda: now["value"],
    )

    # 899 seconds after the monitor was created: still inside the grace.
    now["value"] = started + timedelta(seconds=899)
    monitor.check()
    assert alerts == []

    # One second later the grace has elapsed: the runner is presumed dead.
    now["value"] = started + timedelta(seconds=901)
    monitor.check()
    assert len(alerts) == 1
    assert "missing" in alerts[0]


def test_a_stale_heartbeat_alerts_without_waiting_for_the_grace(
    monkeypatch,
) -> None:
    """A recorded but old heartbeat is proof the runner stopped, not a gap."""

    started = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    stale = (started - timedelta(seconds=1000)).isoformat()
    alerts = []

    monkeypatch.setattr(
        run_scheduler.urllib.request,
        "urlopen",
        lambda request, timeout: Response(
            {"items": [{"recorded_at": stale}], "total": 1, "limit": 1, "offset": 0}
        ),
    )
    monkeypatch.setattr(
        "app.services.alerting.send_telegram",
        lambda settings, *, text: alerts.append(text) or True,
    )
    monitor = run_scheduler.HeartbeatMonitor(
        SimpleNamespace(smoke_heartbeat_stale_seconds=900),
        now=lambda: started,
    )

    monitor.check()

    assert len(alerts) == 1
    assert "stale" in alerts[0]


def test_heartbeat_stale_seconds_falls_back_to_the_settings_default(
    monkeypatch,
) -> None:
    """The fallback must come from Settings, not from a duplicated literal."""

    from app.core.config import Settings

    monkeypatch.delenv("SMOKE_HEARTBEAT_STALE_SECONDS", raising=False)

    assert run_scheduler.heartbeat_stale_seconds() == (
        Settings.model_fields["smoke_heartbeat_stale_seconds"].default
    )


def test_heartbeat_stale_seconds_reads_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("SMOKE_HEARTBEAT_STALE_SECONDS", "120")

    assert run_scheduler.heartbeat_stale_seconds() == 120


def test_heartbeat_stale_seconds_does_not_need_the_application_settings(
    monkeypatch,
) -> None:
    """The scheduler must not build the app-wide Settings to read a number."""

    monkeypatch.setenv("APP_ENV", "production")
    for name in (
        "DATABASE_URL",
        "OPERATOR_API_KEY",
        "LLM_PROVIDER",
        "LLM_MODEL",
        "LLM_API_KEY",
        "ALERT_WEBHOOK_URL",
        "ALERT_TELEGRAM_BOT_TOKEN",
        "ALERT_TELEGRAM_CHAT_ID",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("SMOKE_HEARTBEAT_STALE_SECONDS", raising=False)

    assert run_scheduler.heartbeat_stale_seconds() > 0


def test_detection_post_behavior_is_unchanged(monkeypatch) -> None:
    captured = []

    def open_request(request, timeout):
        captured.append((request, timeout))
        return Response(
            {
                "incidents_created": 1,
                "incidents_updated": 2,
                "evaluated_services": 3,
            }
        )

    monkeypatch.setattr(run_scheduler.urllib.request, "urlopen", open_request)
    monkeypatch.setattr(run_scheduler, "OPERATOR_KEY", "operator-placeholder")

    run_scheduler.run_once()

    request, timeout = captured[0]
    assert request.method == "POST"
    assert request.full_url.endswith("/api/v1/detection/run")
    assert json.loads(request.data) == {"window_seconds": run_scheduler.WINDOW}
    assert request.headers["X-operator-key"] == "operator-placeholder"
    assert timeout == 30


def test_heartbeat_failure_is_best_effort(monkeypatch) -> None:
    monkeypatch.setattr(
        run_scheduler.urllib.request,
        "urlopen",
        lambda request, timeout: (_ for _ in ()).throw(OSError("offline")),
    )
    monitor = run_scheduler.HeartbeatMonitor(
        SimpleNamespace(smoke_heartbeat_stale_seconds=900)
    )

    monitor.check()
    monitor.check()

    assert monitor.alerted is False
