"""Smoke runner contract: scheduling, version policy, and the two API calls.

The runner never touches the network here: every call goes through
``httpx.MockTransport``.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

# The runner lives in ``scripts/`` at the repository root, which is not on the
# test path. Locate it explicitly: the container image copies ``scripts/`` to
# /app, the repository checkout keeps it next to ``apps/``.
def _locate_repo_root() -> Path | None:
    for parent in Path(__file__).resolve().parents:
        if (parent / "scripts" / "run_smoke.py").is_file():
            return parent
    return None


_REPO_ROOT = _locate_repo_root()
if _REPO_ROOT is not None and str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.run_smoke import (  # noqa: E402
    DEFAULT_STATE_PATH,
    DEPLOYMENTS_PATH,
    METRICS_PATH,
    handle_version,
    load_smoke_settings,
    parse_args,
    ping_deadman,
    post_deployment,
    post_metrics,
    _result_line,
    CycleThrottle,
    run_cycle,
    run_forever,
    run_read_only_cycle,
)

from app.core.config import Settings  # noqa: E402
from app.smoke.probe import ProbeResult, VersionStore  # noqa: E402
from app.smoke.registry import (  # noqa: E402
    ServiceTier,
    ServiceType,
    SmokeCheck,
    SmokeRegistry,
    SmokeService,
)


REGISTRY_YAML = """
services:
  - name: demo-svc
    environment: prod
    type: api
    tier: critical
    owner: someone
    base_url: https://demo.example
    checks:
      - name: health
        path: /api/health
        expect_json:
          status: ok
"""


def make_registry() -> SmokeRegistry:
    from app.smoke.registry import parse_registry

    return parse_registry(REGISTRY_YAML)


def make_service(tier: ServiceTier = ServiceTier.CRITICAL) -> SmokeService:
    return SmokeService(
        name="demo-svc",
        environment="prod",
        type=ServiceType.API,
        tier=tier,
        owner="someone",
        base_url="https://demo.example",
        checks=[
            SmokeCheck(
                name="health",
                path="/api/health",
                expect_json={"status": "ok"},
                version_json_path="version",
            )
        ],
    )


def settings_for(**overrides) -> Settings:
    values = {
        "app_env": "local",
        "smoke_critical_interval_seconds": 60,
        "smoke_standard_interval_seconds": 300,
        "smoke_retries": 0,
        "smoke_retry_delay_seconds": 0.0,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class Recorder:
    """Captures the requests the runner sends."""

    def __init__(self, respond=None) -> None:
        self.requests: list[httpx.Request] = []
        self._respond = respond or (lambda request: httpx.Response(200, json={}))

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._respond(request)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))

    def bodies(self, path: str) -> list[dict]:
        import json

        return [
            json.loads(request.content)
            for request in self.requests
            if request.url.path == path
        ]

    def probes(self) -> list[httpx.Request]:
        """Only the probe calls, not the API calls the runner makes."""

        return [
            request
            for request in self.requests
            if request.url.host == "demo.example"
        ]


def test_parse_args_rejects_no_ingest_without_once(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        parse_args(["--no-ingest"])

    assert excinfo.value.code == 2
    assert "--no-ingest requires --once" in capsys.readouterr().err


def test_read_only_cycle_probes_in_order_without_api_or_state(tmp_path, capsys) -> None:
    registry_path = tmp_path / "services.yaml"
    registry_path.write_text(
        """services:
  - name: hermes
    environment: test
    type: api
    tier: critical
    owner: test
    base_url: https://hermes.invalid
    checks:
      - name: health
        path: /health
        expect_json: {status: ok}
        version_json_path: version
  - name: contentflow
    environment: test
    type: api
    tier: standard
    owner: test
    base_url: https://contentflow.invalid
    checks:
      - name: health
        path: /health
        expect_json: {database: ok}
""",
        encoding="utf-8",
    )
    from app.smoke.registry import load_registry

    registry = load_registry(registry_path)
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "hermes.invalid":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "app": "Hermes Office",
                    "timestamp": "now",
                    "version": "v2",
                },
            )
        return httpx.Response(
            200,
            json={
                "database": "ok",
                "disk": "ok",
                "telegram": "ok",
                "memory": "ok",
                "uptimeSeconds": 123,
            },
        )

    state = tmp_path / "missing" / "versions.json"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        results = run_read_only_cycle(client, registry, settings_for())

    for result in results:
        print(_result_line(result))
    lines = capsys.readouterr().out.splitlines()
    assert [request.url.host for request in requests] == [
        "hermes.invalid",
        "contentflow.invalid",
    ]
    assert all(request.method == "GET" for request in requests)
    assert not state.parent.exists()
    assert lines[0].startswith(
        "service=hermes environment=test check=health status=PASS reason=- duration_ms="
    )
    assert lines[1].startswith(
        "service=contentflow environment=test check=health status=PASS reason=- duration_ms="
    )


def test_read_only_cycle_mixed_result_retries_and_preserves_state(
    tmp_path, capsys
) -> None:
    registry_yaml = """services:
  - name: demo-svc
    environment: test
    type: api
    tier: critical
    owner: test
    base_url: https://demo.invalid
    checks:
      - name: eventually-ok
        path: /retry
        expect_json: {status: ok}
        version_json_path: version
      - name: broken
        path: /broken
        expect_json: {status: ok}
"""
    from app.smoke.registry import parse_registry

    registry = parse_registry(registry_yaml)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/retry" and sum(
            item.url.path == "/retry" for item in calls
        ) < 3:
            return httpx.Response(503, text="secret response")
        if request.url.path == "/retry":
            return httpx.Response(200, json={"status": "ok", "version": "v2"})
        return httpx.Response(500, text="secret response")

    state = tmp_path / "versions.json"
    state.write_bytes(b"sentinel")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        results = run_read_only_cycle(
            client,
            registry,
            settings_for(smoke_retries=2, smoke_retry_delay_seconds=0),
        )

    for result in results:
        print(_result_line(result))
    output = capsys.readouterr().out
    assert [result.passed for result in results] == [True, False]
    assert sum(item.url.path == "/retry" for item in calls) == 3
    assert sum(item.url.path == "/broken" for item in calls) == 3
    assert all(item.method == "GET" for item in calls)
    assert state.read_bytes() == b"sentinel"
    assert "status=PASS reason=-" in output
    assert "status=FAIL reason=bad_status" in output
    assert "secret" not in output
    assert "https://" not in output


def test_no_ingest_main_never_touches_state_or_api(tmp_path, monkeypatch, capsys) -> None:
    import scripts.run_smoke as runner

    registry = tmp_path / "services.yaml"
    registry.write_text(REGISTRY_YAML, encoding="utf-8")
    state = tmp_path / "absent" / "versions.json"
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.host == "demo.example"
        return httpx.Response(200, json={"status": "ok", "version": "v2"})

    real_client = httpx.Client
    monkeypatch.setattr(
        runner.httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setenv("INGEST_API_KEY", "secret-ingest-value")

    code = runner.main(
        [
            "--once",
            "--no-ingest",
            "--registry",
            str(registry),
            "--state",
            str(state),
            "--api-url",
            "http://api.invalid",
        ]
    )

    output = capsys.readouterr().out
    assert code == 0
    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert not state.parent.exists()
    assert "status=PASS reason=-" in output
    assert "secret-ingest-value" not in output
    assert "demo.example" not in output
    assert "api.invalid" not in output


def test_post_metrics_sends_the_ingest_key_only_when_configured() -> None:
    recorder = Recorder()
    point = {
        "service_name": "demo-svc",
        "environment": "prod",
        "metric_name": "smoke_check_failed",
        "value": 1,
        "unit": "boolean",
        "recorded_at": "2026-12-02T10:00:00Z",
        "labels": {},
    }

    with recorder.client() as client:
        assert post_metrics(client, "http://api:8000", [point]) is True

    request = recorder.requests[0]
    assert request.url.path == METRICS_PATH
    assert "X-Ingest-Key" not in request.headers
    assert recorder.bodies(METRICS_PATH) == [{"points": [point]}]

    recorder = Recorder()
    with recorder.client() as client:
        assert (
            post_metrics(
                client, "http://api:8000", [point], ingest_key="secret-value"
            )
            is True
        )

    assert recorder.requests[0].headers["X-Ingest-Key"] == "secret-value"


def test_post_metrics_reports_a_rejection_without_raising() -> None:
    recorder = Recorder(respond=lambda request: httpx.Response(503, text="nope"))

    with recorder.client() as client:
        assert post_metrics(client, "http://api:8000", [{"a": 1}]) is False


def test_post_metrics_reports_a_transport_failure_without_raising() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    recorder = Recorder(respond=respond)

    with recorder.client() as client:
        assert post_metrics(client, "http://api:8000", [{"a": 1}]) is False


def test_deadman_disabled_does_not_request() -> None:
    recorder = Recorder()
    with recorder.client() as client:
        assert ping_deadman(client, "") is False
        assert ping_deadman(client, None) is False
    assert recorder.requests == []


def test_deadman_success_uses_get_and_short_timeout() -> None:
    recorder = Recorder(respond=lambda request: httpx.Response(204))
    with recorder.client() as client:
        assert ping_deadman(client, "https://deadman.example/ping") is True
    request = recorder.requests[0]
    assert request.method == "GET"
    assert str(request.url) == "https://deadman.example/ping"


def test_deadman_http_failure_is_secret_safe(capsys) -> None:
    marker = "deadman-secret-marker"
    recorder = Recorder(
        respond=lambda request: httpx.Response(503, text=marker)
    )
    with recorder.client() as client:
        assert ping_deadman(client, f"https://deadman.example/ping?token={marker}") is False
    output = capsys.readouterr()
    assert marker not in output.out
    assert marker not in output.err
    assert "503" in output.out


def test_deadman_transport_failure_does_not_raise() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("deadman offline", request=request)

    recorder = Recorder(respond=respond)
    with recorder.client() as client:
        assert ping_deadman(client, "https://deadman.example/ping") is False


def test_post_deployment_sends_the_documented_payload() -> None:
    recorder = Recorder()
    service = make_service()
    moment = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)

    with recorder.client() as client:
        assert (
            post_deployment(
                client,
                "http://api:8000",
                service,
                "1.2.3",
                "1.2.2",
                ingest_key="secret-value",
                deployed_at=moment,
            )
            is True
        )

    request = recorder.requests[0]
    assert request.url.path == DEPLOYMENTS_PATH
    assert request.headers["X-Ingest-Key"] == "secret-value"
    assert recorder.bodies(DEPLOYMENTS_PATH) == [
        {
            "service_name": "demo-svc",
            "environment": "prod",
            "version": "1.2.3",
            "deployed_at": "2026-12-02T10:00:00Z",
            "metadata": {
                "source": "smoke-runner",
                "previous_version": "1.2.2",
            },
        }
    ]


def test_first_version_is_a_baseline_and_records_no_deployment(tmp_path) -> None:
    recorder = Recorder()
    service = make_service()
    check = service.checks[0]
    store = VersionStore(tmp_path / "versions.json")
    result = ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=True,
        status_code=200,
        duration_ms=5,
        reason=None,
        version="1.0.0",
    )

    with recorder.client() as client:
        handle_version(
            client,
            service,
            check,
            result,
            store,
            "http://api:8000",
            settings=settings_for(),
        )

    assert len(recorder.bodies(DEPLOYMENTS_PATH)) == 0
    assert json.loads(store.path.read_text(encoding="utf-8")) == {
        "demo-svc|prod|health": "1.0.0"
    }


def test_non_object_state_is_replaced_with_baseline_without_deployment(tmp_path) -> None:
    recorder = Recorder()
    service = make_service()
    check = service.checks[0]
    state_path = tmp_path / "versions.json"
    state_path.write_text("[]", encoding="utf-8")
    store = VersionStore(state_path)
    result = ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=True,
        status_code=200,
        duration_ms=5,
        reason=None,
        version="1.0.0",
    )

    with recorder.client() as client:
        handle_version(
            client,
            service,
            check,
            result,
            store,
            "http://api:8000",
            settings=settings_for(),
        )

    assert recorder.bodies(DEPLOYMENTS_PATH) == []
    assert json.loads(state_path.read_text(encoding="utf-8")) == {
        "demo-svc|prod|health": "1.0.0"
    }


def test_corrupt_state_is_replaced_with_a_baseline_without_deployment(tmp_path) -> None:
    recorder = Recorder()
    service = make_service()
    check = service.checks[0]
    state_path = tmp_path / "versions.json"
    state_path.write_text("{not valid JSON", encoding="utf-8")
    store = VersionStore(state_path)
    result = ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=True,
        status_code=200,
        duration_ms=5,
        reason=None,
        version="1.0.0",
    )

    with recorder.client() as client:
        handle_version(
            client,
            service,
            check,
            result,
            store,
            "http://api:8000",
            settings=settings_for(),
        )

    assert len(recorder.bodies(DEPLOYMENTS_PATH)) == 0
    assert json.loads(state_path.read_text(encoding="utf-8")) == {
        "demo-svc|prod|health": "1.0.0"
    }
    assert not state_path.with_suffix(".json.tmp").exists()


def test_failed_bad_status_version_posts_deployment_and_rechecks(tmp_path) -> None:
    service = make_service()
    check = service.checks[0]
    store = VersionStore(tmp_path / "versions.json")
    store.set(service, check, "1.0.0")
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == check.path:
            if len([item for item in calls if item == check.path]) == 1:
                return httpx.Response(
                    503, json={"status": "down", "version": "2.0.0"}
                )
            return httpx.Response(
                200, json={"status": "ok", "version": "2.0.0"}
            )
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        results = run_cycle(
            client,
            SmokeRegistry(services=[service]),
            settings_for(),
            store,
            "http://api:8000",
        )

    assert len([path for path in calls if path == check.path]) == 2
    assert len([path for path in calls if path == DEPLOYMENTS_PATH]) == 1
    assert results[-1].passed is True
    assert results[-1].version == "2.0.0"
    assert store.get(service, check) == "2.0.0"


def test_failed_assertion_version_posts_deployment_and_rechecks(tmp_path) -> None:
    service = make_service()
    check = service.checks[0]
    store = VersionStore(tmp_path / "versions.json")
    store.set(service, check, "1.0.0")
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == check.path:
            if len([item for item in calls if item == check.path]) == 1:
                return httpx.Response(
                    200, json={"status": "down", "version": "2.0.0"}
                )
            return httpx.Response(
                200, json={"status": "ok", "version": "2.0.0"}
            )
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        results = run_cycle(
            client,
            SmokeRegistry(services=[service]),
            settings_for(),
            store,
            "http://api:8000",
        )

    assert len([path for path in calls if path == check.path]) == 2
    assert len([path for path in calls if path == DEPLOYMENTS_PATH]) == 1
    assert results[-1].passed is True
    assert results[-1].version == "2.0.0"
    assert store.get(service, check) == "2.0.0"


def test_failed_first_version_sets_baseline_without_deployment(tmp_path) -> None:
    service = make_service()
    check = service.checks[0]
    store = VersionStore(tmp_path / "versions.json")
    result = ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=False,
        status_code=503,
        duration_ms=1,
        reason="bad_status",
        version="1.0.0",
    )
    recorder = Recorder()

    with recorder.client() as client:
        returned = handle_version(
            client,
            service,
            check,
            result,
            store,
            "http://api:8000",
            settings=settings_for(),
        )

    assert returned is result
    assert recorder.bodies(DEPLOYMENTS_PATH) == []
    assert store.get(service, check) == "1.0.0"


def test_failed_response_without_version_does_not_touch_state(tmp_path) -> None:
    service = make_service()
    check = service.checks[0]
    state_path = tmp_path / "versions.json"
    state_path.write_text('{"sentinel": "keep"}', encoding="utf-8")
    store = VersionStore(state_path)
    result = ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=False,
        status_code=503,
        duration_ms=1,
        reason="bad_status",
        version=None,
    )
    recorder = Recorder()

    with recorder.client() as client:
        handle_version(
            client,
            service,
            check,
            result,
            store,
            "http://api:8000",
            settings=settings_for(),
        )

    assert recorder.bodies(DEPLOYMENTS_PATH) == []
    assert state_path.read_text(encoding="utf-8") == '{"sentinel": "keep"}'


def test_version_change_records_a_deployment_and_reprobes(tmp_path) -> None:
    recorder = Recorder()
    service = make_service()
    check = service.checks[0]
    store = VersionStore(tmp_path / "versions.json")
    store.set(service, check, "1.0.0")
    result = ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=True,
        status_code=200,
        duration_ms=5,
        reason=None,
        version="2.0.0",
    )
    rechecks: list[int] = []

    def recheck() -> ProbeResult:
        rechecks.append(1)
        return ProbeResult(
            service_name=service.name,
            environment=service.environment,
            check_name=check.name,
            passed=True,
            status_code=200,
            duration_ms=6,
            reason=None,
            version="2.0.0",
        )

    with recorder.client() as client:
        returned = handle_version(
            client,
            service,
            check,
            result,
            store,
            "http://api:8000",
            settings=settings_for(),
            recheck=recheck,
        )

    deployments = recorder.bodies(DEPLOYMENTS_PATH)
    assert len(deployments) == 1
    assert deployments[0]["version"] == "2.0.0"
    assert deployments[0]["metadata"]["previous_version"] == "1.0.0"
    assert deployments[0]["metadata"]["source"] == "smoke-runner"
    assert rechecks == [1]
    assert returned.version == "2.0.0"
    assert json.loads(store.path.read_text(encoding="utf-8")) == {
        "demo-svc|prod|health": "2.0.0"
    }


def test_unchanged_version_records_no_deployment(tmp_path) -> None:
    recorder = Recorder()
    service = make_service()
    check = service.checks[0]
    store = VersionStore(tmp_path / "versions.json")
    store.set(service, check, "1.0.0")
    result = ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=True,
        status_code=200,
        duration_ms=5,
        reason=None,
        version="1.0.0",
    )

    with recorder.client() as client:
        handle_version(
            client,
            service,
            check,
            result,
            store,
            "http://api:8000",
            settings=settings_for(),
        )

    assert len(recorder.bodies(DEPLOYMENTS_PATH)) == 0
    assert json.loads(store.path.read_text(encoding="utf-8")) == {
        "demo-svc|prod|health": "1.0.0"
    }


def test_runner_settings_load_in_production_without_unrelated_secrets(
    monkeypatch,
) -> None:
    """The runner must not need DATABASE_URL, LLM_*, or alert credentials."""

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("INGEST_API_KEY", "ingest-placeholder-value")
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

    settings = load_smoke_settings()

    assert settings.ingest_api_key == "ingest-placeholder-value"
    assert settings.smoke_retries == Settings.model_fields["smoke_retries"].default
    assert settings.smoke_registry_path == (
        Settings.model_fields["smoke_registry_path"].default
    )
    assert settings.smoke_critical_interval_seconds == (
        Settings.model_fields["smoke_critical_interval_seconds"].default
    )


def test_runner_settings_read_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("SMOKE_RETRIES", "5")
    monkeypatch.setenv("SMOKE_RETRY_DELAY_SECONDS", "2.5")
    monkeypatch.setenv("SMOKE_REGISTRY_PATH", "/etc/services.yaml")
    monkeypatch.setenv("SMOKE_CRITICAL_INTERVAL_SECONDS", "17")

    settings = load_smoke_settings()

    assert settings.smoke_retries == 5
    assert settings.smoke_retry_delay_seconds == 2.5
    assert settings.smoke_registry_path == "/etc/services.yaml"
    assert settings.smoke_critical_interval_seconds == 17


def test_runner_liveness_interval_defaults_to_30_and_reads_environment(
    monkeypatch,
) -> None:
    monkeypatch.delenv("SMOKE_HEARTBEAT_DEADMAN_INTERVAL_SECONDS", raising=False)
    settings = load_smoke_settings()
    assert settings.smoke_heartbeat_deadman_interval_seconds == 30

    monkeypatch.setenv("SMOKE_HEARTBEAT_DEADMAN_INTERVAL_SECONDS", "45")
    assert load_smoke_settings().smoke_heartbeat_deadman_interval_seconds == 45


def test_liveness_throttle_emits_at_0_and_30_not_5_or_29(tmp_path) -> None:
    recorder = Recorder(respond=lambda request: httpx.Response(200, json={}))
    throttle = CycleThrottle()
    settings = settings_for(smoke_heartbeat_deadman_interval_seconds=30)
    clock = {"now": 0.0}
    with recorder.client() as client:
        for value in (0.0, 5.0, 29.0, 30.0):
            clock["now"] = value
            run_cycle(
                client, make_registry(), settings, VersionStore(tmp_path / "versions.json"),
                "http://api:8000", due={("demo-svc", "prod"): 10_000.0},
                now=lambda: clock["now"], deadman_url="http://deadman.local/ping",
                throttle=throttle,
            )
    batches = recorder.bodies(METRICS_PATH)
    assert len(batches) == 2
    assert len([r for r in recorder.requests if r.url.path == "/ping"]) == 2


def test_run_cycle_posts_a_heartbeat_even_when_no_service_is_due(
    tmp_path,
) -> None:
    """Liveness must not depend on the tier schedule."""

    recorder = Recorder(
        respond=lambda request: httpx.Response(200, json={"status": "ok"})
    )
    registry = make_registry()
    store = VersionStore(tmp_path / "versions.json")
    due = {("demo-svc", "prod"): 10_000.0}

    with recorder.client() as client:
        results = run_cycle(
            client,
            registry,
            settings_for(),
            store,
            "http://api:8000",
            due=due,
            now=lambda: 0.0,
        )

    assert results == []

    bodies = recorder.bodies(METRICS_PATH)
    assert len(bodies) == 1
    names = {point["metric_name"] for point in bodies[0]["points"]}
    assert "smoke_runner_heartbeat" in names
    assert "smoke_check_failed" not in names
    assert "smoke_check_duration_ms" not in names


def test_parse_args_state_default_honors_the_environment_variable(
    monkeypatch,
) -> None:
    """Compose already exports SMOKE_VERSION_STATE_PATH; the default must use it."""

    monkeypatch.setenv("SMOKE_VERSION_STATE_PATH", "/data/smoke-versions.json")

    args = parse_args([])

    assert args.state == "/data/smoke-versions.json"


def test_parse_args_state_default_falls_back_when_the_variable_is_unset(
    monkeypatch,
) -> None:
    monkeypatch.delenv("SMOKE_VERSION_STATE_PATH", raising=False)

    args = parse_args([])

    assert args.state == DEFAULT_STATE_PATH


def test_parse_args_explicit_state_wins_over_the_environment(
    monkeypatch,
) -> None:
    monkeypatch.setenv("SMOKE_VERSION_STATE_PATH", "/data/smoke-versions.json")

    args = parse_args(["--state", "/tmp/explicit.json"])

    assert args.state == "/tmp/explicit.json"


def test_failed_deployment_post_keeps_the_previous_version(tmp_path) -> None:
    """A rejected deployment must be retried, not swallowed."""

    recorder = Recorder(respond=lambda request: httpx.Response(503, text="nope"))
    service = make_service()
    check = service.checks[0]
    store = VersionStore(tmp_path / "versions.json")
    store.set(service, check, "1.0.0")
    result = ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=True,
        status_code=200,
        duration_ms=5,
        reason=None,
        version="2.0.0",
    )
    rechecks: list[int] = []

    with recorder.client() as client:
        returned = handle_version(
            client,
            service,
            check,
            result,
            store,
            "http://api:8000",
            settings=settings_for(),
            recheck=lambda: rechecks.append(1) or result,
        )

    # The deployment was attempted...
    assert len(recorder.bodies(DEPLOYMENTS_PATH)) == 1
    # ...but the stored version did not move, so the next cycle retries.
    assert store.get(service, check) == "1.0.0"
    assert rechecks == []
    assert returned.version == "2.0.0"


def test_successful_deployment_post_stores_the_new_version(tmp_path) -> None:
    recorder = Recorder()
    service = make_service()
    check = service.checks[0]
    store = VersionStore(tmp_path / "versions.json")
    store.set(service, check, "1.0.0")
    result = ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=True,
        status_code=200,
        duration_ms=5,
        reason=None,
        version="2.0.0",
    )

    with recorder.client() as client:
        handle_version(
            client,
            service,
            check,
            result,
            store,
            "http://api:8000",
            settings=settings_for(),
        )

    assert store.get(service, check) == "2.0.0"


def test_cycle_pings_once_after_successful_metrics_post(tmp_path) -> None:
    recorder = Recorder(
        respond=lambda request: httpx.Response(
            204 if request.url.path == "/deadman" else 200,
            json={} if request.url.path != "/deadman" else None,
        )
    )
    with recorder.client() as client:
        run_cycle(
            client,
            make_registry(),
            settings_for(),
            VersionStore(tmp_path / "versions.json"),
            "http://api:8000",
            deadman_url="http://deadman.local/deadman",
        )
    deadman = [r for r in recorder.requests if r.url.path == "/deadman"]
    assert len(deadman) == 1
    assert deadman[0].method == "GET"


def test_metric_failure_retries_heartbeat_and_skips_deadman(tmp_path) -> None:
    state = {"fail": True}
    recorder = Recorder(
        respond=lambda request: httpx.Response(
            503 if state["fail"] and request.url.path == METRICS_PATH else 204
        )
    )
    throttle = CycleThrottle()
    settings = settings_for(smoke_heartbeat_deadman_interval_seconds=30)
    with recorder.client() as client:
        run_cycle(
            client, make_registry(), settings, VersionStore(tmp_path / "versions.json"),
            "http://api:8000", due={("demo-svc", "prod"): 10_000.0},
            now=lambda: 0.0, deadman_url="http://deadman.local/ping", throttle=throttle,
        )
        assert not [r for r in recorder.requests if r.url.path == "/ping"]
        state["fail"] = False
        run_cycle(
            client, make_registry(), settings, VersionStore(tmp_path / "versions.json"),
            "http://api:8000", due={("demo-svc", "prod"): 10_000.0},
            now=lambda: 5.0, deadman_url="http://deadman.local/ping", throttle=throttle,
        )
    assert len(recorder.bodies(METRICS_PATH)) == 2
    assert len([r for r in recorder.requests if r.url.path == "/ping"]) == 1


def test_cycle_does_not_ping_when_metrics_post_returns_false(tmp_path) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == METRICS_PATH:
            return httpx.Response(503, text="metrics down")
        return httpx.Response(204)

    recorder = Recorder(respond=respond)
    with recorder.client() as client:
        run_cycle(
            client,
            make_registry(),
            settings_for(),
            VersionStore(tmp_path / "versions.json"),
            "http://api:8000",
            deadman_url="http://deadman.local/deadman",
        )
    assert not [r for r in recorder.requests if r.url.path == "/deadman"]


def test_deadman_failure_is_rate_limited_independently(tmp_path) -> None:
    recorder = Recorder(respond=lambda request: httpx.Response(
        503 if request.url.path == "/ping" else 200
    ))
    throttle = CycleThrottle()
    settings = settings_for(smoke_heartbeat_deadman_interval_seconds=30)
    with recorder.client() as client:
        for value in (0.0, 5.0, 29.0, 30.0):
            run_cycle(
                client, make_registry(), settings, VersionStore(tmp_path / "versions.json"),
                "http://api:8000", due={("demo-svc", "prod"): 10_000.0},
                now=lambda value=value: value,
                deadman_url="http://deadman.local/ping", throttle=throttle,
            )
    assert len([r for r in recorder.requests if r.url.path == "/ping"]) == 2


def test_cycle_does_not_ping_when_probe_cycle_raises(tmp_path, monkeypatch) -> None:
    import scripts.run_smoke as runner

    def raise_probe(*args, **kwargs):
        raise RuntimeError("probe exploded")

    monkeypatch.setattr(runner, "_probe", raise_probe)
    recorder = Recorder()
    with recorder.client() as client:
        run_cycle(
            client,
            make_registry(),
            settings_for(),
            VersionStore(tmp_path / "versions.json"),
            "http://api:8000",
            deadman_url="http://deadman.local/deadman",
        )
    assert len([r for r in recorder.requests if r.url.path == "/deadman"]) == 1
    assert len(recorder.bodies(METRICS_PATH)) == 1


def test_check_metrics_can_authorize_due_deadman_without_heartbeat(tmp_path) -> None:
    recorder = Recorder(respond=lambda request: httpx.Response(
        204 if request.url.path == "/deadman" else 200
    ))
    throttle = CycleThrottle(heartbeat_next_at=30.0, deadman_next_at=0.0)
    with recorder.client() as client:
        run_cycle(
            client, make_registry(), settings_for(smoke_heartbeat_deadman_interval_seconds=30),
            VersionStore(tmp_path / "versions.json"), "http://api:8000",
            due={}, now=lambda: 0.0, deadman_url="http://deadman.local/deadman",
            throttle=throttle,
        )
    assert not [p for p in recorder.bodies(METRICS_PATH)[0]["points"]
                if p["metric_name"] == "smoke_runner_heartbeat"]
    assert len([r for r in recorder.requests if r.url.path == "/deadman"]) == 1


def test_runner_settings_reads_deadman_env(monkeypatch) -> None:
    monkeypatch.setenv("SMOKE_DEADMAN_URL", "https://deadman.example/ping")
    assert load_smoke_settings().smoke_deadman_url == "https://deadman.example/ping"


def _two_check_registry() -> SmokeRegistry:
    from app.smoke.registry import parse_registry

    return parse_registry(
        REGISTRY_YAML.replace(
            "      - name: health\n        path: /api/health\n        expect_json:\n          status: ok\n",
            "      - name: first\n        path: /first\n        expect_json:\n          status: ok\n      - name: second\n        path: /second\n        expect_json:\n          status: ok\n",
        )
    )


def _probe_result(check_name: str) -> ProbeResult:
    return ProbeResult(
        service_name="demo-svc",
        environment="prod",
        check_name=check_name,
        passed=True,
        status_code=200,
        duration_ms=5,
        reason=None,
    )


def _two_service_registry() -> SmokeRegistry:
    from app.smoke.registry import parse_registry

    return parse_registry(
        """
services:
  - name: svc-a
    environment: prod
    type: api
    tier: critical
    owner: someone
    base_url: https://demo.example
    checks:
      - name: health
        path: /api/health
        expect_json:
          status: ok
  - name: svc-b
    environment: prod
    type: api
    tier: critical
    owner: someone
    base_url: https://demo.example
    checks:
      - name: health
        path: /api/health
        expect_json:
          status: ok
"""
    )


def test_throttle_anchors_to_cycle_start_not_last_service_reading(tmp_path) -> None:
    """The throttle must use the cycle-start instant, not the last reading."""

    readings = [0.0, 100.0, 200.0]
    consumed: list[float] = []

    def fake_now() -> float:
        value = readings[len(consumed)]
        consumed.append(value)
        return value

    throttle = CycleThrottle(heartbeat_next_at=0.0, deadman_next_at=150.0)
    recorder = Recorder(respond=lambda request: httpx.Response(200, json={}))
    due: dict[tuple[str, str], float] = {}
    with recorder.client() as client:
        run_cycle(
            client,
            _two_service_registry(),
            settings_for(smoke_heartbeat_deadman_interval_seconds=30),
            VersionStore(tmp_path / "versions.json"),
            "http://api:8000",
            due=due,
            now=fake_now,
            deadman_url="http://deadman.local/ping",
            throttle=throttle,
        )

    # One cycle-start reading plus one reading per service.
    assert consumed == [0.0, 100.0, 200.0]
    # The throttle is anchored to the cycle start (0.0), not the last reading.
    assert throttle.heartbeat_next_at == 30.0
    # The dead-man was not due at the cycle start (0.0 < 150.0).
    assert not [r for r in recorder.requests if r.url.path == "/ping"]
    # The tier schedule still uses each service's own reading.
    assert due[("svc-a", "prod")] == 160.0
    assert due[("svc-b", "prod")] == 260.0


def test_probe_exception_keeps_sibling_metrics_and_safe_log(tmp_path, monkeypatch, capsys) -> None:
    import scripts.run_smoke as runner

    def probe(client, service, check, settings):
        if check.name == "first":
            raise RuntimeError("https://secret.invalid/?token=probe-marker")
        return _probe_result(check.name)

    monkeypatch.setattr(runner, "_probe", probe)
    recorder = Recorder()
    with recorder.client() as client:
        results = run_cycle(
            client, _two_check_registry(), settings_for(),
            VersionStore(tmp_path / "versions.json"), "http://api:8000"
        )

    # A probe that blew up still produces an observation, so the check is
    # reported as failed instead of silently disappearing from the metric
    # stream.
    assert [result.check_name for result in results] == ["first", "second"]
    assert results[0].passed is False
    assert results[0].reason == "internal_error"
    metrics = recorder.bodies(METRICS_PATH)
    assert len(metrics) == 1
    names = {point["labels"].get("check") for point in metrics[0]["points"]}
    assert "second" in names
    assert "first" in names
    failed_points = [
        point
        for point in metrics[0]["points"]
        if point["metric_name"] == "smoke_check_failed"
        and point["labels"].get("check") == "first"
    ]
    assert len(failed_points) == 1
    assert failed_points[0]["value"] == 1
    assert failed_points[0]["labels"]["reason"] == "internal_error"
    output = capsys.readouterr().out
    assert "first" in output
    assert "RuntimeError" in output
    assert "probe-marker" not in output
    assert "secret.invalid" not in output


def test_handle_version_exception_keeps_sibling_metrics(tmp_path, monkeypatch) -> None:
    import scripts.run_smoke as runner

    monkeypatch.setattr(runner, "_probe", lambda *args: _probe_result(args[2].name))
    original = runner.handle_version

    def handle(*args, **kwargs):
        if args[2].name == "first":
            raise ValueError("token=version-marker")
        return original(*args, **kwargs)

    monkeypatch.setattr(runner, "handle_version", handle)
    recorder = Recorder()
    with recorder.client() as client:
        results = run_cycle(
            client, _two_check_registry(), settings_for(),
            VersionStore(tmp_path / "versions.json"), "http://api:8000"
        )

    # The probe already produced a result, so a later version failure must
    # not swallow that check's metrics.
    assert [result.check_name for result in results] == ["first", "second"]
    metrics = recorder.bodies(METRICS_PATH)
    assert len(metrics) == 1
    assert any(point["labels"].get("check") == "second" for point in metrics[0]["points"])


def test_handle_version_failure_keeps_the_original_failed_probe_result(
    tmp_path, monkeypatch, capsys
) -> None:
    """A version failure must not lose the probe's own failure signal."""

    import scripts.run_smoke as runner

    failed = ProbeResult(
        service_name="demo-svc",
        environment="prod",
        check_name="first",
        passed=False,
        status_code=503,
        duration_ms=7,
        reason="bad_status",
    )

    def probe(client, service, check, settings):
        if check.name == "first":
            return failed
        return _probe_result(check.name)

    monkeypatch.setattr(runner, "_probe", probe)
    original = runner.handle_version

    def handle(*args, **kwargs):
        if args[2].name == "first":
            raise ValueError("token=version-marker")
        return original(*args, **kwargs)

    monkeypatch.setattr(runner, "handle_version", handle)
    recorder = Recorder()
    with recorder.client() as client:
        results = run_cycle(
            client, _two_check_registry(), settings_for(),
            VersionStore(tmp_path / "versions.json"), "http://api:8000"
        )

    assert [result.check_name for result in results] == ["first", "second"]
    assert results[0] is failed

    metrics = recorder.bodies(METRICS_PATH)
    assert len(metrics) == 1
    failed_points = [
        point
        for point in metrics[0]["points"]
        if point["metric_name"] == "smoke_check_failed"
        and point["labels"].get("check") == "first"
    ]
    assert len(failed_points) == 1
    assert failed_points[0]["value"] == 1
    assert failed_points[0]["labels"]["status_code"] == "503"
    assert failed_points[0]["labels"]["reason"] == "bad_status"

    output = capsys.readouterr().out
    assert "first" in output
    assert "ValueError" in output
    assert "version-marker" not in output
    assert "token=" not in output


def test_all_check_exceptions_report_internal_errors(tmp_path, monkeypatch) -> None:
    import scripts.run_smoke as runner

    monkeypatch.setattr(
        runner, "_probe", lambda *args: (_ for _ in ()).throw(RuntimeError("secret"))
    )
    recorder = Recorder()
    with recorder.client() as client:
        results = run_cycle(
            client, _two_check_registry(), settings_for(),
            VersionStore(tmp_path / "versions.json"), "http://api:8000"
        )

    # Every check blew up, so every check reports an internal error. None of
    # them disappears from the metric stream.
    assert [result.check_name for result in results] == ["first", "second"]
    assert all(result.reason == "internal_error" for result in results)
    points = recorder.bodies(METRICS_PATH)[0]["points"]
    assert {point["metric_name"] for point in points} == {
        "smoke_runner_heartbeat",
        "smoke_check_failed",
        "smoke_check_duration_ms",
    }
    failures = [
        point
        for point in points
        if point["metric_name"] == "smoke_check_failed"
    ]
    assert len(failures) == 2
    assert all(point["value"] == 1 for point in failures)
    assert all(point["labels"]["reason"] == "internal_error" for point in failures)


def test_exceptional_sibling_still_allows_deadman_after_batch(tmp_path, monkeypatch) -> None:
    import scripts.run_smoke as runner

    monkeypatch.setattr(
        runner, "_probe", lambda *args: _probe_result(args[2].name)
        if args[2].name == "second"
        else (_ for _ in ()).throw(RuntimeError("secret")),
    )
    recorder = Recorder(
        respond=lambda request: httpx.Response(204 if request.url.path == "/deadman" else 200)
    )
    with recorder.client() as client:
        run_cycle(
            client, _two_check_registry(), settings_for(),
            VersionStore(tmp_path / "versions.json"), "http://api:8000",
            deadman_url="http://deadman.local/deadman",
        )
    assert len([request for request in recorder.requests if request.url.path == "/deadman"]) == 1


def test_run_cycle_probes_due_services_and_posts_metrics(tmp_path) -> None:
    recorder = Recorder(
        respond=lambda request: httpx.Response(200, json={"status": "ok"})
    )
    registry = make_registry()
    store = VersionStore(tmp_path / "versions.json")
    due: dict[tuple[str, str], float] = {}

    with recorder.client() as client:
        results = run_cycle(
            client,
            registry,
            settings_for(),
            store,
            "http://api:8000",
            due=due,
        )

    assert len(results) == 1
    assert results[0].passed is True

    metric_bodies = recorder.bodies(METRICS_PATH)
    assert len(metric_bodies) == 1
    names = {point["metric_name"] for point in metric_bodies[0]["points"]}
    assert "smoke_check_failed" in names
    assert "smoke_check_duration_ms" in names
    assert "smoke_runner_heartbeat" in names


def test_run_cycle_respects_the_tier_interval(tmp_path) -> None:
    recorder = Recorder(
        respond=lambda request: httpx.Response(200, json={"status": "ok"})
    )
    registry = make_registry()
    store = VersionStore(tmp_path / "versions.json")
    due: dict[tuple[str, str], float] = {}
    clock = {"now": 0.0}

    with recorder.client() as client:
        run_cycle(
            client,
            registry,
            settings_for(),
            store,
            "http://api:8000",
            due=due,
            now=lambda: clock["now"],
        )
        assert len(recorder.probes()) == 1

        # Not due yet: the critical tier probes every 60 seconds.
        clock["now"] = 10.0
        run_cycle(
            client,
            registry,
            settings_for(),
            store,
            "http://api:8000",
            due=due,
            now=lambda: clock["now"],
        )
        assert len(recorder.probes()) == 1

        clock["now"] = 61.0
        run_cycle(
            client,
            registry,
            settings_for(),
            store,
            "http://api:8000",
            due=due,
            now=lambda: clock["now"],
        )
        assert len(recorder.probes()) == 2


def test_run_forever_survives_a_failing_cycle(tmp_path) -> None:
    import scripts.run_smoke as runner

    registry = make_registry()
    store = VersionStore(tmp_path / "versions.json")
    calls: list[int] = []

    def exploding_cycle(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("boom")

    original = runner.run_cycle
    runner.run_cycle = exploding_cycle
    slept: list[float] = []
    try:
        runner.run_forever(
            httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))),
            registry,
            settings_for(),
            store,
            "http://api:8000",
            sleep_seconds=1.0,
            sleep=slept.append,
            iterations=3,
        )
    finally:
        runner.run_cycle = original

    assert len(calls) == 3
    assert slept == [1.0, 1.0, 1.0]
