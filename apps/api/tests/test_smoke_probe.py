"""Smoke probe contract: HTTP outcome classification, retries, and metrics.

The probe never touches the network in these tests: every HTTP call goes
through ``httpx.MockTransport``, so a failure is a property of the code, not
of a live service.
"""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from app.smoke import probe as probe_module
from app.smoke.probe import (
    FAILURE_REASONS,
    METRIC_DURATION,
    METRIC_FAILED,
    METRIC_HEARTBEAT,
    REASON_ASSERTION_FAILED,
    REASON_BAD_REDIRECT,
    REASON_BAD_STATUS,
    REASON_CONNECT_ERROR,
    REASON_TIMEOUT,
    UNIT_BOOLEAN,
    UNIT_MS,
    ProbeResult,
    VersionStore,
    extract_version,
    heartbeat_point,
    metric_points,
    probe_check,
)
from app.smoke.registry import ServiceTier, ServiceType, SmokeCheck, SmokeService


def make_service(
    *,
    name: str = "demo-svc",
    environment: str = "prod",
    base_url: str = "https://demo.example",
    tier: ServiceTier = ServiceTier.CRITICAL,
) -> SmokeService:
    return SmokeService(
        name=name,
        environment=environment,
        type=ServiceType.API,
        tier=tier,
        owner="someone",
        base_url=base_url,
        checks=[make_check()],
    )


def make_check(
    *,
    name: str = "health",
    path: str = "/api/health",
    expect_status: int = 200,
    expect_json: dict | None = None,
    expect_contains: str | None = None,
    follow_redirects: bool = True,
    version_json_path: str | None = None,
) -> SmokeCheck:
    return SmokeCheck(
        name=name,
        path=path,
        expect_status=expect_status,
        expect_json=expect_json if expect_json is not None else {"status": "ok"},
        expect_contains=expect_contains,
        follow_redirects=follow_redirects,
        version_json_path=version_json_path,
    )


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_probe_passes_when_status_and_body_match() -> None:
    service = make_service()
    check = make_check()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok"})

    result = probe_check(client_for(handler), service=service, check=check)

    assert result.passed is True
    assert result.reason is None
    assert result.status_code == 200
    assert result.service_name == "demo-svc"
    assert result.environment == "prod"
    assert result.check_name == "health"
    assert result.duration_ms >= 1


def test_probe_matches_nested_json_dict_as_recursive_subset() -> None:
    service = make_service()
    check = make_check(expect_json={"health": {"database": "ok"}})

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "health": {
                    "database": "ok",
                    "disk": "ok",
                    "memory": {"status": "ok", "usedMb": 42},
                },
                "timestamp": "2026-12-03T00:00:00Z",
            },
        )

    result = probe_check(client_for(handler), service=service, check=check, retries=0)

    assert result.passed is True
    assert result.reason is None


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        (
            {"status": "ok"},
            {
                "status": "ok",
                "app": "Hermes Office",
                "timestamp": "2026-12-03T00:00:00Z",
            },
        ),
        (
            {"database": "ok"},
            {
                "database": "ok",
                "disk": "ok",
                "telegram": "ok",
                "memory": "ok",
                "uptimeSeconds": 123,
            },
        ),
    ],
)
def test_probe_ignores_extra_top_level_health_keys(expected, actual) -> None:
    service = make_service()
    check = make_check(expect_json=expected)

    result = probe_check(
        client_for(lambda request: httpx.Response(200, json=actual)),
        service=service,
        check=check,
        retries=0,
    )

    assert result.passed is True


def test_probe_reports_nested_wrong_value_with_dotted_path() -> None:
    service = make_service()
    check = make_check(expect_json={"health": {"database": "ok"}})

    result = probe_check(
        client_for(
            lambda request: httpx.Response(
                200, json={"health": {"database": "down"}}
            )
        ),
        service=service,
        check=check,
        retries=0,
    )

    assert result.passed is False
    assert result.reason == REASON_ASSERTION_FAILED
    assert "health.database" in result.detail
    assert "down" in result.detail
    assert "ok" in result.detail


def test_probe_reports_nested_missing_key_with_dotted_path() -> None:
    service = make_service()
    check = make_check(expect_json={"health": {"database": "ok"}})

    result = probe_check(
        client_for(lambda request: httpx.Response(200, json={"health": {"disk": "ok"}})),
        service=service,
        check=check,
        retries=0,
    )

    assert result.passed is False
    assert result.reason == REASON_ASSERTION_FAILED
    assert "health.database" in result.detail


@pytest.mark.parametrize(
    ("expected", "actual", "passes"),
    [
        (["ok", "ready"], ["ok", "ready"], True),
        (["ok", "ready"], ["ready", "ok"], False),
        ([{"status": "ok"}], [{"status": "ok", "extra": True}], False),
    ],
)
def test_probe_compares_lists_as_exact_whole_values(expected, actual, passes) -> None:
    service = make_service()
    check = make_check(expect_json={"checks": expected})

    result = probe_check(
        client_for(lambda request: httpx.Response(200, json={"checks": actual})),
        service=service,
        check=check,
        retries=0,
    )

    assert result.passed is passes


def test_probe_reports_bad_status() -> None:
    service = make_service()
    check = make_check()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    result = probe_check(client_for(handler), service=service, check=check, retries=0)

    assert result.passed is False
    assert result.reason == REASON_BAD_STATUS
    assert result.status_code == 503


def test_probe_reports_assertion_failure_on_html_200() -> None:
    """A 200 that answers with the SPA shell must not read as healthy."""

    service = make_service()
    check = make_check(expect_json={"status": "ok"})

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text="<!doctype html><html><body>spa</body></html>"
        )

    result = probe_check(client_for(handler), service=service, check=check, retries=0)

    assert result.passed is False
    assert result.reason == REASON_ASSERTION_FAILED
    assert result.status_code == 200


def test_probe_reports_timeout() -> None:
    service = make_service()
    check = make_check()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    result = probe_check(client_for(handler), service=service, check=check, retries=0)

    assert result.passed is False
    assert result.reason == REASON_TIMEOUT
    assert result.status_code is None
    assert result.duration_ms >= 1


def test_probe_reports_connect_error() -> None:
    service = make_service()
    check = make_check()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    result = probe_check(client_for(handler), service=service, check=check, retries=0)

    assert result.passed is False
    assert result.reason == REASON_CONNECT_ERROR
    assert result.status_code is None


def test_probe_reports_bad_redirect_when_redirects_are_disabled() -> None:
    service = make_service()
    check = make_check(follow_redirects=False)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://demo.example/new"})

    result = probe_check(client_for(handler), service=service, check=check, retries=0)

    assert result.passed is False
    assert result.reason == REASON_BAD_REDIRECT
    assert result.status_code == 302


def test_probe_maps_any_transport_failure_to_the_closed_reason_set() -> None:
    """A failure must never escape as an exception or as an unknown reason."""

    service = make_service()
    check = make_check()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.RequestError("protocol exploded", request=request)

    result = probe_check(client_for(handler), service=service, check=check, retries=0)

    assert result.passed is False
    assert result.reason in FAILURE_REASONS
    assert result.reason == REASON_CONNECT_ERROR


def test_invalid_url_is_classified_as_connect_error() -> None:
    """A malformed URL must not escape the probe and kill the whole cycle."""

    service = make_service()
    check = make_check()

    class ExplodingClient:
        def request(self, *args, **kwargs):
            raise httpx.InvalidURL("malformed boundary data")

    result = probe_check(
        ExplodingClient(),  # type: ignore[arg-type]
        service=service,
        check=check,
        retries=0,
    )

    assert result.passed is False
    assert result.reason == REASON_CONNECT_ERROR
    assert result.reason in FAILURE_REASONS


def test_probe_retries_the_configured_number_of_times() -> None:
    service = make_service()
    check = make_check()
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(500, text="boom")

    slept: list[float] = []
    result = probe_check(
        client_for(handler),
        service=service,
        check=check,
        retries=2,
        retry_delay_seconds=0.25,
        sleep=slept.append,
    )

    assert result.passed is False
    assert result.reason == REASON_BAD_STATUS
    assert len(calls) == 3  # initial attempt plus two retries
    assert slept == [0.25, 0.25]


def test_probe_stops_retrying_after_a_pass() -> None:
    service = make_service()
    check = make_check()
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"status": "ok"})

    result = probe_check(
        client_for(handler),
        service=service,
        check=check,
        retries=2,
        retry_delay_seconds=0.0,
        sleep=lambda _: None,
    )

    assert result.passed is True
    assert len(calls) == 1


def test_failure_reasons_are_a_closed_set() -> None:
    assert set(FAILURE_REASONS) == {
        REASON_TIMEOUT,
        REASON_CONNECT_ERROR,
        REASON_BAD_STATUS,
        REASON_ASSERTION_FAILED,
        REASON_BAD_REDIRECT,
        probe_module.REASON_INTERNAL_ERROR,
    }

def test_internal_error_is_a_declared_failure_reason() -> None:
    assert probe_module.REASON_INTERNAL_ERROR == "internal_error"

def test_internal_error_result_is_a_failed_observation_without_secrets() -> None:
    """A probe that blew up is a failed observation, not a missing one."""

    service = make_service()
    check = make_check()

    result = probe_module.internal_error_result(
        service,
        check,
        error_type="RuntimeError",
        duration_ms=7,
    )

    assert result.passed is False
    assert result.reason == probe_module.REASON_INTERNAL_ERROR
    assert result.status_code is None
    assert result.duration_ms == 7
    assert result.detail == "RuntimeError"
    assert result.labels()["reason"] == probe_module.REASON_INTERNAL_ERROR

def test_internal_error_result_never_carries_the_exception_message() -> None:
    """The helper only accepts the exception type, never free text."""

    service = make_service()
    check = make_check()

    result = probe_module.internal_error_result(
        service,
        check,
        error_type="RuntimeError",
        duration_ms=1,
    )

    assert result.detail == "RuntimeError"
    assert "http" not in result.detail
    assert "token" not in result.detail
    assert "http" not in str(result.labels())

def test_internal_error_result_clamps_the_duration() -> None:
    service = make_service()
    check = make_check()

    result = probe_module.internal_error_result(
        service, check, error_type="RuntimeError", duration_ms=-5
    )

    assert result.duration_ms == 0


def test_extract_version_reads_a_dotted_path() -> None:
    assert extract_version({"meta": {"version": "1.2.3"}}, "meta.version") == "1.2.3"
    assert extract_version({"version": "1"}, "meta.version") is None
    assert extract_version({"version": 7}, "version") == "7"


def test_probe_reads_the_version_from_the_body() -> None:
    service = make_service()
    check = make_check(version_json_path="version")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok", "version": "1.4.0"})

    result = probe_check(client_for(handler), service=service, check=check)

    assert result.version == "1.4.0"


def test_probe_reads_the_version_before_bad_status_classification() -> None:
    service = make_service()
    check = make_check(version_json_path="version")

    result = probe_check(
        client_for(
            lambda request: httpx.Response(
                503, json={"status": "down", "version": "2.0.0"}
            )
        ),
        service=service,
        check=check,
        retries=0,
    )

    assert result.passed is False
    assert result.reason == REASON_BAD_STATUS
    assert result.version == "2.0.0"


def test_probe_reads_the_version_before_assertion_failure_classification() -> None:
    service = make_service()
    check = make_check(version_json_path="version")

    result = probe_check(
        client_for(
            lambda request: httpx.Response(
                200, json={"status": "down", "version": "2.0.0"}
            )
        ),
        service=service,
        check=check,
        retries=0,
    )

    assert result.passed is False
    assert result.reason == REASON_ASSERTION_FAILED
    assert result.version == "2.0.0"


def test_probe_leaves_version_empty_for_a_non_json_response() -> None:
    service = make_service()
    check = make_check(version_json_path="version")

    result = probe_check(
        client_for(lambda request: httpx.Response(503, text="unavailable")),
        service=service,
        check=check,
        retries=0,
    )

    assert result.reason == REASON_BAD_STATUS
    assert result.version is None


def test_probe_does_not_extract_version_without_a_configured_path() -> None:
    service = make_service()
    check = make_check()

    result = probe_check(
        client_for(
            lambda request: httpx.Response(
                503, json={"status": "down", "version": "2.0.0"}
            )
        ),
        service=service,
        check=check,
        retries=0,
    )

    assert result.reason == REASON_BAD_STATUS
    assert result.version is None




def test_metric_points_use_the_documented_contract() -> None:
    failed = ProbeResult(
        service_name="demo-svc",
        environment="prod",
        check_name="health",
        passed=False,
        status_code=500,
        duration_ms=42,
        reason=REASON_BAD_STATUS,
    )
    passed = ProbeResult(
        service_name="demo-svc",
        environment="prod",
        check_name="health",
        passed=True,
        status_code=200,
        duration_ms=7,
        reason=None,
    )

    points = metric_points([failed, passed])

    by_name = {}
    for point in points:
        by_name.setdefault(point["metric_name"], []).append(point)

    failed_points = by_name[METRIC_FAILED]
    assert len(failed_points) == 2
    assert failed_points[0]["value"] == 1
    assert failed_points[0]["unit"] == UNIT_BOOLEAN
    assert failed_points[0]["labels"] == {
        "check": "health",
        "status_code": "500",
        "duration_ms": "42",
        "reason": REASON_BAD_STATUS,
    }
    assert failed_points[1]["value"] == 0
    assert failed_points[1]["labels"]["reason"] == ""

    duration_points = by_name[METRIC_DURATION]
    assert len(duration_points) == 2
    assert duration_points[0]["value"] == 42.0
    assert duration_points[0]["unit"] == UNIT_MS
    assert duration_points[0]["labels"]["check"] == "health"


def test_heartbeat_point_uses_the_documented_contract() -> None:
    point = heartbeat_point(service_name="demo-svc", environment="prod")

    assert point["metric_name"] == METRIC_HEARTBEAT
    assert point["service_name"] == "demo-svc"
    assert point["environment"] == "prod"
    assert point["value"] == 1
    assert point["unit"] == UNIT_BOOLEAN


def test_version_store_persists_and_reloads(tmp_path) -> None:
    path = tmp_path / "versions.json"
    service = make_service()
    check = make_check()

    store = VersionStore(path)
    assert store.get(service, check) is None
    store.set(service, check, "1.0.0")

    reloaded = VersionStore(path)
    assert reloaded.get(service, check) == "1.0.0"


def test_version_store_warns_when_malformed_json_is_ignored(tmp_path, caplog) -> None:
    path = tmp_path / "private-name.json"
    path.write_text("{secret malformed", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="app.smoke.probe"):
        assert VersionStore(path).get(make_service(), make_check()) is None

    assert caplog.messages == ["Smoke version state ignored: invalid JSON"]
    assert "private-name" not in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.parametrize(
    ("raw", "type_name"),
    [("[]", "list"), ("null", "NoneType"), ('"secret"', "str"), ("42", "int"), ("true", "bool")],
)
def test_version_store_treats_valid_non_object_json_as_empty(
    tmp_path, caplog, raw, type_name
) -> None:
    path = tmp_path / "versions.json"
    path.write_text(raw, encoding="utf-8")
    service = make_service()
    check = make_check()
    store = VersionStore(path)

    with caplog.at_level(logging.WARNING, logger="app.smoke.probe"):
        assert store.get(service, check) is None
        store.set(service, check, "2.0.0")

    assert caplog.messages == [
        f"Smoke version state ignored: expected JSON object, got {type_name}"
    ]
    assert "versions.json" not in caplog.text
    assert "secret" not in caplog.text
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "demo-svc|prod|health": "2.0.0"
    }


def test_version_store_missing_file_and_valid_object_are_silent(tmp_path, caplog) -> None:
    service = make_service()
    check = make_check()
    missing = tmp_path / "missing.json"
    valid = tmp_path / "valid.json"
    valid.write_text('{"demo-svc|prod|health": "1.0.0"}', encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="app.smoke.probe"):
        assert VersionStore(missing).get(service, check) is None
        assert VersionStore(valid).get(service, check) == "1.0.0"

    assert caplog.records == []


def test_version_store_survives_a_corrupt_file(tmp_path) -> None:
    path = tmp_path / "versions.json"
    path.write_text("not json at all", encoding="utf-8")
    service = make_service()
    check = make_check()

    store = VersionStore(path)
    assert store.get(service, check) is None
