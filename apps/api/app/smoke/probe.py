"""Smoke probe execution: one HTTP check, its retries, and its metrics.

The probe is deliberately separate from the runner loop
(:mod:`scripts.run_smoke`) so it can be tested with an ``httpx``
``MockTransport`` without a network or a running API.

Failure reasons are a closed set, because they end up in the metric labels
and in the detection rule:

``timeout``
    the request exceeded the configured timeout;
``connect_error``
    the host could not be reached (DNS, refused connection, TLS failure);
``bad_status``
    the response status differs from ``expect_status``;
``assertion_failed``
    the body did not satisfy ``expect_json`` / ``expect_contains``;
``bad_redirect``
    the service answered with a redirect while redirects are disabled.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.core.logging import get_logger
from app.smoke.registry import SmokeCheck, SmokeService

logger = get_logger(__name__)

REASON_TIMEOUT = "timeout"
REASON_CONNECT_ERROR = "connect_error"
REASON_BAD_STATUS = "bad_status"
REASON_ASSERTION_FAILED = "assertion_failed"
REASON_BAD_REDIRECT = "bad_redirect"
# The probe itself blew up before it could judge the service. It is a
# monitoring fault, not a service fault, but the check is still not proven
# healthy, so it is reported as a failed observation.
REASON_INTERNAL_ERROR = "internal_error"

FAILURE_REASONS = (
    REASON_TIMEOUT,
    REASON_CONNECT_ERROR,
    REASON_BAD_STATUS,
    REASON_ASSERTION_FAILED,
    REASON_BAD_REDIRECT,
    REASON_INTERNAL_ERROR,
)

METRIC_FAILED = "smoke_check_failed"
METRIC_DURATION = "smoke_check_duration_ms"
METRIC_HEARTBEAT = "smoke_runner_heartbeat"

UNIT_BOOLEAN = "boolean"
UNIT_MS = "ms"


@dataclass(frozen=True)
class ProbeResult:
    """Outcome of one probe of one check."""

    service_name: str
    environment: str
    check_name: str
    passed: bool
    status_code: int | None
    duration_ms: int
    reason: str | None = None
    detail: str = ""
    version: str | None = None

    def labels(self) -> dict[str, Any]:
        """Metric labels: the detection rule groups by ``check``."""

        return {
            "check": self.check_name,
            "status_code": str(self.status_code or ""),
            "duration_ms": str(self.duration_ms),
            "reason": self.reason or "",
        }


def _iso_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def internal_error_result(
    service: SmokeService,
    check: SmokeCheck,
    *,
    error_type: str,
    duration_ms: int = 0,
) -> ProbeResult:
    """A failed observation for a probe that raised instead of answering.

    The check could not be judged, so it is reported as failed (never as a
    missing observation). Only the exception *type* is kept: a message may
    carry a URL, a token or a response body, and none of that may leave the
    process.
    """

    return ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=False,
        status_code=None,
        duration_ms=max(0, duration_ms),
        reason=REASON_INTERNAL_ERROR,
        detail=error_type,
    )


def extract_version(payload: Any, path: str) -> str | None:
    """Read a dotted path out of a decoded JSON body."""

    current = payload
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    if isinstance(current, (str, int, float)):
        return str(current)
    return None


def _json_matches(
    body: Any, expected: dict[str, Any], path: str = ""
) -> tuple[bool, str]:
    """Recursively subset-match dictionaries; compare other JSON values exactly."""

    if not isinstance(body, dict):
        location = path or "response body"
        return False, f"{location} is not a JSON object"
    for key, value in expected.items():
        location = f"{path}.{key}" if path else key
        if key not in body:
            return False, f"missing key {location!r}"
        actual = body[key]
        if isinstance(value, dict):
            matched, detail = _json_matches(actual, value, location)
            if not matched:
                return False, detail
        elif actual != value:
            return False, f"key {location!r} is {actual!r}, expected {value!r}"
    return True, ""


def _evaluate_body(
    body_text: str, check: SmokeCheck
) -> tuple[bool, str]:
    """Apply the content assertions of one check to a response body."""

    if check.expect_json is not None:
        try:
            decoded = json.loads(body_text)
        except ValueError:
            return False, "response body is not valid JSON"
        ok, detail = _json_matches(decoded, check.expect_json)
        if not ok:
            return False, detail
    if check.expect_contains is not None:
        if check.expect_contains not in body_text:
            return False, (
                f"body does not contain {check.expect_contains!r}"
            )
    if check.expect_not_contains is not None:
        if check.expect_not_contains in body_text:
            return False, (
                f"body contains the forbidden string "
                f"{check.expect_not_contains!r}"
            )
    return True, ""


def probe_check(
    client: httpx.Client,
    *,
    service: SmokeService,
    check: SmokeCheck,
    retries: int = 2,
    retry_delay_seconds: float = 1.0,
    sleep: Any = time.sleep,
) -> ProbeResult:
    """Probe one check, retrying up to ``retries`` times before giving up.

    Every attempt is measured; the reported duration is the last attempt.
    """

    url = service.url_for(check)
    last: ProbeResult | None = None

    for attempt in range(retries + 1):
        started = time.perf_counter()
        try:
            response = client.request(
                check.method_upper,
                url,
                timeout=check.timeout_s,
                follow_redirects=check.follow_redirects,
            )
        except httpx.TimeoutException:
            duration_ms = max(1, int((time.perf_counter() - started) * 1000))
            last = ProbeResult(
                service_name=service.name,
                environment=service.environment,
                check_name=check.name,
                passed=False,
                status_code=None,
                duration_ms=duration_ms,
                reason=REASON_TIMEOUT,
                detail=f"timeout after {check.timeout_s}s",
            )
        except httpx.TransportError:
            duration_ms = max(1, int((time.perf_counter() - started) * 1000))
            last = ProbeResult(
                service_name=service.name,
                environment=service.environment,
                check_name=check.name,
                passed=False,
                status_code=None,
                duration_ms=duration_ms,
                reason=REASON_CONNECT_ERROR,
                detail="could not reach the host",
            )
        except (httpx.RequestError, httpx.InvalidURL):
            # Any other request-level failure (protocol error, malformed URL,
            # too many redirects) is still "the service did not answer", so
            # it must land in the closed reason set instead of escaping as
            # an exception.
            duration_ms = max(1, int((time.perf_counter() - started) * 1000))
            last = ProbeResult(
                service_name=service.name,
                environment=service.environment,
                check_name=check.name,
                passed=False,
                status_code=None,
                duration_ms=duration_ms,
                reason=REASON_CONNECT_ERROR,
                detail="could not reach the host",
            )
        else:
            duration_ms = max(1, int((time.perf_counter() - started) * 1000))
            last = _result_from_response(
                response, service=service, check=check, duration_ms=duration_ms
            )
            if last.passed:
                return last

        if attempt < retries:
            sleep(retry_delay_seconds)

    assert last is not None
    return last


def _result_from_response(
    response: httpx.Response,
    *,
    service: SmokeService,
    check: SmokeCheck,
    duration_ms: int,
) -> ProbeResult:
    """Turn one HTTP response into a probe result."""

    version = None
    if check.version_json_path:
        try:
            decoded = response.json()
        except ValueError:
            decoded = None
        version = extract_version(decoded, check.version_json_path)

    def build(passed: bool, reason: str | None, detail: str) -> ProbeResult:
        return ProbeResult(
            service_name=service.name,
            environment=service.environment,
            check_name=check.name,
            passed=passed,
            status_code=response.status_code,
            duration_ms=duration_ms,
            reason=reason,
            detail=detail,
            version=version,
        )

    status = response.status_code
    if 300 <= status < 400 and not check.follow_redirects:
        return build(False, REASON_BAD_REDIRECT, f"redirect (HTTP {status})")

    if status != check.expect_status:
        return build(
            False,
            REASON_BAD_STATUS,
            f"HTTP {status}, expected {check.expect_status}",
        )

    body_text = response.text
    ok, detail = _evaluate_body(body_text, check)
    if not ok:
        return build(False, REASON_ASSERTION_FAILED, detail)

    return ProbeResult(
        service_name=service.name,
        environment=service.environment,
        check_name=check.name,
        passed=True,
        status_code=response.status_code,
        duration_ms=duration_ms,
        reason=None,
        detail="",
        version=version,
    )


def metric_points(results: list[ProbeResult]) -> list[dict[str, Any]]:
    """Build the ingest payload for one cycle of probe results."""

    points: list[dict[str, Any]] = []
    for result in results:
        recorded_at = _iso_now()
        points.append(
            {
                "service_name": result.service_name,
                "environment": result.environment,
                "metric_name": METRIC_FAILED,
                "value": 0 if result.passed else 1,
                "unit": UNIT_BOOLEAN,
                "recorded_at": recorded_at,
                "labels": result.labels(),
            }
        )
        points.append(
            {
                "service_name": result.service_name,
                "environment": result.environment,
                "metric_name": METRIC_DURATION,
                "value": float(result.duration_ms),
                "unit": UNIT_MS,
                "recorded_at": recorded_at,
                "labels": {
                    "check": result.check_name,
                    "status_code": str(result.status_code or ""),
                },
            }
        )
    return points


def heartbeat_point(
    *, service_name: str, environment: str
) -> dict[str, Any]:
    """The heartbeat metric: proof that the runner is still alive."""

    return {
        "service_name": service_name,
        "environment": environment,
        "metric_name": METRIC_HEARTBEAT,
        "value": 1,
        "unit": UNIT_BOOLEAN,
        "recorded_at": _iso_now(),
        "labels": {},
    }


@dataclass
class VersionStore:
    """Small on-disk state: the last version seen for every check.

    A JSON file keeps the runner free of database access (it only speaks
    HTTP to the ingest API), and the file is tiny.
    """

    path: Path
    _data: dict[str, str] = field(default_factory=dict, init=False)
    _loaded: bool = field(default=False, init=False)

    def _key(self, service: SmokeService, check: SmokeCheck) -> str:
        return f"{service.name}|{service.environment}|{check.name}"

    def load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            self._data = {}
            return
        try:
            decoded = json.loads(raw)
        except ValueError:
            logger.warning("Smoke version state ignored: invalid JSON")
            self._data = {}
            return
        if not isinstance(decoded, dict):
            logger.warning(
                "Smoke version state ignored: expected JSON object, got %s",
                type(decoded).__name__,
            )
            self._data = {}
            return
        self._data = {
            str(key): str(value)
            for key, value in decoded.items()
            if isinstance(value, (str, int, float))
        }

    def get(self, service: SmokeService, check: SmokeCheck) -> str | None:
        self.load()
        return self._data.get(self._key(service, check))

    def set(self, service: SmokeService, check: SmokeCheck, version: str) -> None:
        self.load()
        self._data[self._key(service, check)] = version
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self._data, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)
