"""Deterministic bad-deploy scenario, registry boundary, and CLI verifier.

The verifier is exercised twice:

* against a fake API client (fast, deterministic failure modes), and
* end to end through the real API + a real collector, so the CLI code path
  itself is proven - not a re-implementation of it inside the test.

The collector used here is a minimal stub implementing the shared contract
(``POST /tickets`` and ``GET /events``); the real collector has its own
tests.
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.models import Incident, IncidentEvidence
from scripts import alert_collector, run_scenario as runner

BASE = datetime(2025, 12, 3, 12, 0, tzinfo=timezone.utc)


# --- collector ---------------------------------------------------------------


def _make_collector(out_path: str) -> ThreadingHTTPServer:
    """The real local collector: the strict one the runner talks to."""

    alert_collector.OUT_PATH = out_path
    return ThreadingHTTPServer(("127.0.0.1", 0), alert_collector.Handler)


def _read_events(path: str) -> list[dict]:
    try:
        raw = open(path, encoding="utf-8").read()
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


# --- fake API client --------------------------------------------------------


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def json(self) -> dict:
        return self._payload


class _FakeClient:
    """Minimal stand-in for the API, driven by canned responses.

    The first detection run creates the incident; every later run reports the
    auto-resolve, which is what the API does once the smoke check passes.
    """

    def __init__(
        self,
        *,
        detail: dict,
        incident: dict,
        investigation_id: str = "11111111-1111-1111-1111-111111111111",
        incident_id: str = "22222222-2222-2222-2222-222222222222",
    ) -> None:
        self.detail = detail
        self.incident = incident
        self.investigation_id = investigation_id
        self.incident_id = incident_id
        self.detection_runs = 0

    def post(self, url: str, json: Any = None, headers: Any = None) -> _FakeResponse:
        if url.endswith("/api/v1/detection/run"):
            self.detection_runs += 1
            action = "created" if self.detection_runs == 1 else "auto_resolved"
            return _FakeResponse(
                {
                    "results": [
                        {
                            "rule": "smoke_check_failed",
                            "action": action,
                            "incident_id": self.incident_id,
                        }
                    ]
                }
            )
        if "/investigations" in url:
            return _FakeResponse({"id": self.investigation_id}, status_code=202)
        return _FakeResponse({"accepted": 1, "rejected": 0})

    def get(self, url: str) -> _FakeResponse:
        if "/investigations/" in url:
            return _FakeResponse(self.detail)
        return _FakeResponse(self.incident)


def _detail(*, with_deployment: bool = True) -> dict:
    evidence = [
        {"id": str(uuid.uuid4()), "type": "metric", "summary": "s", "timestamp": ""}
    ]
    if with_deployment:
        evidence.append(
            {
                "id": str(uuid.uuid4()),
                "type": "deployment",
                "summary": "s",
                "timestamp": "",
            }
        )
    return {"id": "x", "status": "completed", "evidence": evidence}


def _collector_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _events_response(events: list[dict], headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(200, json={"events": events}, headers=headers or {})


_LIFECYCLE_EVENTS = [
    {
        "incident_id": "22222222-2222-2222-2222-222222222222",
        "event": "create",
        "idempotency_key": "k",
    },
    {
        "incident_id": "22222222-2222-2222-2222-222222222222",
        "event": "resolve",
        "idempotency_key": "k",
    },
]


def _verify_kwargs(**overrides: Any) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "api_url": "http://api",
        "ingest_key": None,
        "collector_url": "http://collector",
    }
    kwargs.update(overrides)
    return kwargs


# --- generator ---------------------------------------------------------------


def test_bad_deploy_generation_is_deterministic_and_phase_ordered() -> None:
    scenario = runner.load_scenario("bad_deploy")
    first = runner.generate_telemetry(scenario, base_time=BASE)
    second = runner.generate_telemetry(scenario, base_time=BASE)

    assert first == second
    assert len(scenario.telemetry["check"]) > 0
    assert scenario.expected["incident_rule"] == "smoke_check_failed"
    assert len(first.deployments) == 1
    assert len(first.metrics) == scenario.telemetry["failure_count"] == 2
    assert len(first.recovery_metrics) == 1

    deployment = first.deployments[0]
    failures = first.metrics
    recovery = first.recovery_metrics[0]
    assert deployment["version"] == scenario.telemetry["version"]
    assert all(point["metric_name"] == "smoke_check_failed" for point in failures)
    assert all(point["value"] == 1 for point in failures)
    assert all(point["unit"] == "boolean" for point in failures)
    assert [point["labels"] for point in failures] == [
        {
            "check": "api-health",
            "status_code": "500",
            "duration_ms": "12",
            "reason": "bad_status",
        }
    ] * 2
    assert recovery["value"] == 0
    assert recovery["unit"] == "boolean"
    assert recovery["labels"] == {
        "check": "api-health",
        "status_code": "200",
        "duration_ms": "8",
        "reason": "",
    }
    timestamps = [
        runner._parse_base_time(deployment["deployed_at"]),
        *[runner._parse_base_time(point["recorded_at"]) for point in failures],
        runner._parse_base_time(recovery["recorded_at"]),
    ]
    assert timestamps == sorted(timestamps)
    assert len(set(timestamps)) == len(timestamps)

    serialized = json.dumps([deployment, *failures, recovery])
    assert "ground_truth" not in serialized
    assert scenario.ground_truth["root_cause"] not in serialized


def test_db_pool_generation_remains_unchanged() -> None:
    generated = runner.generate_telemetry(
        runner.load_scenario("db_pool_exhaustion"), seed=7, base_time=BASE
    )

    assert generated.deployments == []
    assert generated.recovery_metrics == []
    assert generated.aggregates["max_pool_ratio"] == 1.0


# --- registry boundary (review HIGH #3) --------------------------------------


def _write_registry(directory, body: str) -> None:
    (directory / "bad_deploy.yaml").write_text(body, encoding="utf-8")


VALID_REGISTRY = """
services:
  - name: smoke-bad-deploy-demo
    environment: demo
    type: api
    tier: critical
    owner: local-demo
    base_url: http://bad-deploy.invalid
    checks:
      - name: api-health
        path: /health
        expect_json:
          status: ok
"""


def test_bad_deploy_is_parsed_by_the_real_registry_loader(tmp_path) -> None:
    _write_registry(tmp_path, VALID_REGISTRY)
    scenario = runner.load_scenario("bad_deploy", scenarios_dir=tmp_path)

    assert scenario.service_name == "smoke-bad-deploy-demo"
    assert scenario.environment == "demo"
    assert scenario.telemetry["check"] == "api-health"
    assert scenario.telemetry["tier"] == "critical"


def test_bad_deploy_registry_rejects_a_public_base_url(tmp_path) -> None:
    _write_registry(
        tmp_path, VALID_REGISTRY.replace("http://bad-deploy.invalid", "https://pilot.example.com")
    )
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.load_scenario("bad_deploy", scenarios_dir=tmp_path)
    assert "local" in str(excinfo.value).lower()


def test_bad_deploy_registry_rejects_a_check_without_content_assertion(
    tmp_path,
) -> None:
    _write_registry(
        tmp_path,
        VALID_REGISTRY.replace(
            "        expect_json:\n          status: ok\n", ""
        ),
    )
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.load_scenario("bad_deploy", scenarios_dir=tmp_path)
    assert "expect_json or expect_contains" in str(excinfo.value)


def test_bad_deploy_registry_rejects_userinfo_in_the_base_url(tmp_path) -> None:
    _write_registry(
        tmp_path,
        VALID_REGISTRY.replace(
            "http://bad-deploy.invalid", "http://user:secret@bad-deploy.invalid"
        ),
    )
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.load_scenario("bad_deploy", scenarios_dir=tmp_path)
    assert "userinfo" in str(excinfo.value).lower()


def test_bad_deploy_registry_rejects_a_foreign_service_identity(tmp_path) -> None:
    _write_registry(
        tmp_path, VALID_REGISTRY.replace("smoke-bad-deploy-demo", "kicauai")
    )
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.load_scenario("bad_deploy", scenarios_dir=tmp_path)
    assert "smoke-bad-deploy-demo" in str(excinfo.value)


def test_bad_deploy_registry_rejects_a_non_critical_tier(tmp_path) -> None:
    _write_registry(tmp_path, VALID_REGISTRY.replace("tier: critical", "tier: standard"))
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.load_scenario("bad_deploy", scenarios_dir=tmp_path)
    assert "critical" in str(excinfo.value)


# --- scenario id boundary (review MEDIUM #8) ---------------------------------


@pytest.mark.parametrize(
    "scenario_id",
    ["../outside", "a/b", "a\\b", "/etc/passwd", "bad-deploy", "Bad_Deploy"],
)
def test_scenario_id_allowlist_rejects_unsafe_ids(tmp_path, scenario_id: str) -> None:
    with pytest.raises(runner.ScenarioError):
        runner.load_scenario(scenario_id, scenarios_dir=tmp_path)


def test_scenario_path_stays_inside_the_scenarios_directory(tmp_path) -> None:
    path = runner.scenario_path("db_pool_exhaustion", scenarios_dir=tmp_path)
    assert path.parent == tmp_path.resolve()


# --- CLI contract (collector url) --------------------------------------------


def test_parser_accepts_verify_without_a_collector_url() -> None:
    args = runner.parse_args(["bad_deploy", "--verify"])
    assert args.verify is True


def test_verify_without_a_collector_url_fails_at_runtime(monkeypatch, capsys) -> None:
    monkeypatch.delenv("SCENARIO_COLLECTOR_URL", raising=False)
    exit_code = runner.main(["bad_deploy", "--verify", "--dry-run"])
    assert exit_code == 2
    assert "collector" in capsys.readouterr().err.lower()


def test_dry_run_without_verify_needs_no_collector_url(monkeypatch, capsys) -> None:
    monkeypatch.delenv("SCENARIO_COLLECTOR_URL", raising=False)
    exit_code = runner.main(["bad_deploy", "--dry-run"])
    assert exit_code == 0
    assert "collector" not in capsys.readouterr().err.lower()


def test_collector_url_is_read_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("SCENARIO_COLLECTOR_URL", "http://alert-collector:8099/")
    args = runner.parse_args(["bad_deploy", "--verify"])
    assert args.collector_url == "http://alert-collector:8099"


# --- verifier failure modes (review HIGH #1) ---------------------------------


def _generated() -> Any:
    scenario = runner.load_scenario("bad_deploy")
    return runner.generate_telemetry(scenario, base_time=BASE)


def test_verify_fails_when_the_collector_recorded_no_events() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    collector = _collector_client(lambda request: _events_response([]))
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "no ticket events" in str(excinfo.value).lower()


def test_verify_fails_without_deployment_evidence_in_the_investigation() -> None:
    client = _FakeClient(
        detail=_detail(with_deployment=False),
        incident={"status": "resolved", "ticket_id": "T-1"},
    )
    collector = _collector_client(lambda request: _events_response([]))
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "deployment evidence" in str(excinfo.value).lower()


def test_verify_fails_when_the_incident_has_no_ticket_id() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": ""})
    events = [
        {"incident_id": "22222222-2222-2222-2222-222222222222", "event": "create", "idempotency_key": "k"},
        {"incident_id": "22222222-2222-2222-2222-222222222222", "event": "resolve", "idempotency_key": "k"},
    ]
    collector = _collector_client(lambda request: _events_response(events))
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "ticket_id" in str(excinfo.value)


def test_verify_fails_on_a_duplicate_create_event() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    events = [
        {"incident_id": "22222222-2222-2222-2222-222222222222", "event": "create", "idempotency_key": "k"},
        {"incident_id": "22222222-2222-2222-2222-222222222222", "event": "create", "idempotency_key": "k"},
        {"incident_id": "22222222-2222-2222-2222-222222222222", "event": "resolve", "idempotency_key": "k"},
    ]
    collector = _collector_client(lambda request: _events_response(events))
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "create" in str(excinfo.value).lower()


def test_verify_fails_on_mismatched_idempotency_keys() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    events = [
        {"incident_id": "22222222-2222-2222-2222-222222222222", "event": "create", "idempotency_key": "k1"},
        {"incident_id": "22222222-2222-2222-2222-222222222222", "event": "resolve", "idempotency_key": "k2"},
    ]
    collector = _collector_client(lambda request: _events_response(events))
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "idempotency" in str(excinfo.value).lower()


def test_verify_reports_a_collector_http_error() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    collector = _collector_client(lambda request: httpx.Response(503, text="down"))
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "503" in str(excinfo.value)


def test_verify_reports_a_collector_network_error() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    collector = _collector_client(handler)
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "collector" in str(excinfo.value).lower()


def test_verify_fails_when_the_collector_skipped_corrupt_events() -> None:
    """A corrupt event store must not look like a clean ticket lifecycle."""

    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    collector = _collector_client(
        lambda request: _events_response(
            _LIFECYCLE_EVENTS, headers={"X-Skipped-Events": "1"}
        )
    )
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    message = str(excinfo.value).lower()
    assert "skip" in message or "corrupt" in message


def test_verify_fails_when_the_skipped_events_header_is_malformed() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    collector = _collector_client(
        lambda request: _events_response(
            _LIFECYCLE_EVENTS, headers={"X-Skipped-Events": "not-a-number"}
        )
    )
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "skip" in str(excinfo.value).lower()


def test_verify_fails_when_the_skipped_events_header_is_negative() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    collector = _collector_client(
        lambda request: _events_response(
            _LIFECYCLE_EVENTS, headers={"X-Skipped-Events": "-1"}
        )
    )
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "skip" in str(excinfo.value).lower()


def test_verify_fails_on_a_non_decimal_skipped_events_header() -> None:
    """Only a plain base-10 integer is a valid count.

    httpx refuses to put a non-ASCII value in a header, so the guard is
    exercised directly on the parsed header value.
    """

    class _StubResponse:
        headers = {"X-Skipped-Events": "²"}

    with pytest.raises(runner.ScenarioError) as excinfo:
        runner._check_skipped_events(_StubResponse())
    assert "skip" in str(excinfo.value).lower()


def test_verify_fails_on_a_hexadecimal_skipped_events_header() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    collector = _collector_client(
        lambda request: _events_response(
            _LIFECYCLE_EVENTS, headers={"X-Skipped-Events": "0x1"}
        )
    )
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "skip" in str(excinfo.value).lower()


def test_verify_accepts_a_zero_skipped_events_header() -> None:
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    collector = _collector_client(
        lambda request: _events_response(
            _LIFECYCLE_EVENTS, headers={"X-Skipped-Events": "0"}
        )
    )
    result = runner.verify_bad_deploy(
        client,
        _generated(),
        collector_client=collector,
        **_verify_kwargs(),
    )
    assert result["ticket_events"] == 2


def test_verify_rejects_a_clear_threshold_above_ten(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "detection_auto_resolve_clears", 11)
    client = _FakeClient(detail=_detail(), incident={"status": "resolved", "ticket_id": "T-1"})
    collector = _collector_client(lambda request: _events_response([]))
    with pytest.raises(runner.ScenarioError) as excinfo:
        runner.verify_bad_deploy(
            client,
            _generated(),
            collector_client=collector,
            **_verify_kwargs(),
        )
    assert "detection_auto_resolve_clears" in str(excinfo.value)


# --- end to end through the real API and a real collector --------------------


def test_bad_deploy_full_api_sequence(client, monkeypatch, tmp_path) -> None:
    events_path = str(tmp_path / "tickets.jsonl")
    server = _make_collector(events_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        scenario = runner.load_scenario("bad_deploy")
        generated = runner.generate_telemetry(scenario, base_time=BASE)
        settings = get_settings()
        monkeypatch.setattr(
            settings, "smoke_registry_path", str(runner.scenario_path("bad_deploy"))
        )
        monkeypatch.setattr(settings, "detection_auto_resolve_clears", 3)
        monkeypatch.setattr(settings, "llm_provider", "mock")
        monkeypatch.setattr(settings, "llm_model", "mock-model")
        monkeypatch.setattr(settings, "llm_mock_mode", "valid")
        monkeypatch.setattr(settings, "ticket_provider", "webhook")
        monkeypatch.setattr(
            settings,
            "ticket_webhook_url",
            f"http://127.0.0.1:{server.server_port}/tickets",
        )
        monkeypatch.setattr(settings, "ticket_webhook_auth_header", None)
        monkeypatch.setattr(settings, "ticket_webhook_auth_value", None)
        monkeypatch.setattr(settings, "alert_telegram_bot_token", None)
        monkeypatch.setattr(settings, "alert_telegram_chat_id", None)
        monkeypatch.setattr(settings, "alert_webhook_url", None)

        ingest = runner.ingest(client, generated, api_url="http://testserver")
        assert ingest["metrics"]["accepted"] == 2
        assert ingest["deployments"]["accepted"] == 1

        result = runner.verify_bad_deploy(
            client,
            generated,
            api_url="http://testserver",
            ingest_key=None,
            collector_url=f"http://127.0.0.1:{server.server_port}",
        )

        incident_id = result["incident_id"]
        with get_session_factory()() as check_session:
            evidence = list(
                check_session.scalars(
                    select(IncidentEvidence).where(
                        IncidentEvidence.incident_id == incident_id
                    )
                )
            )
            assert sum(item.metric_point_id is not None for item in evidence) == 2
            assert sum(item.deployment_event_id is not None for item in evidence) == 1
            incident = check_session.get(Incident, incident_id)
            assert incident.status.value == "resolved"
            assert incident.ticket_id == result["ticket_id"]
            assert incident.ticket_id

        assert result["status"] == "resolved"
        assert result["clear_cycles"] == 3
        events = _read_events(events_path)
        assert result["ticket_events"] == len(events)
        names = [item["event"] for item in events]
        assert names[0] == "create"
        assert names[-1] == "resolve"
        assert names.count("create") == 1
        assert names.count("resolve") >= 1
        assert len({item["idempotency_key"] for item in events}) == 1
        assert events[0]["idempotency_key"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
