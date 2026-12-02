#!/usr/bin/env python3
"""Deterministic demo scenario runner (Scenario A — ``db_pool_exhaustion``).

The runner reads a scenario YAML, generates deterministic telemetry from
``random.Random(seed)`` and ingests it through the public HTTP API. It never
queries PostgreSQL or an LLM on the generate/ingest path, so it behaves the
same against a local API, a Compose container, or a ``TestClient``.

Ground truth (root cause / affected service) is read from the YAML for the
scenario identifier and evaluation metadata only. It is **never** copied into
log, metric, or deployment payloads.

Cleanup is the one exception to the HTTP-only rule: ``--cleanup`` opens a
session via :mod:`app.core.database` and deletes only telemetry rows that
belong to the scenario's service + environment **and** fall inside the explicit
run window ``[base_time - duration, base_time]``. Incidents, investigations,
and the service row itself are intentionally left untouched (T4 scope).

Examples::

    python -m scripts.run_scenario db_pool_exhaustion
    python -m scripts.run_scenario db_pool_exhaustion --seed 7 \\
        --base-time 2026-10-22T23:00:00Z --report reports/scenario.json
    python -m scripts.run_scenario db_pool_exhaustion --dry-run
    python -m scripts.run_scenario db_pool_exhaustion --cleanup \\
        --base-time 2026-10-22T23:00:00Z

When the API has ``INGEST_API_KEY`` configured, the runner sends the key as
``X-Ingest-Key``: picked up from the environment automatically, or passed
explicitly with ``--ingest-key``.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import math
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlsplit

import httpx
import yaml

DEFAULT_API_URL = "http://localhost:8000"
DEFAULT_BATCH_MAX = 500
MAX_REQUESTS = 100_000

SCENARIOS_DIR = Path(__file__).resolve().parents[1] / "scenarios"

# A scenario id becomes a file name, so it is restricted to characters that
# cannot escape the scenarios directory. The resolved path is checked again
# below; the allowlist is the first, cheap gate.
SCENARIO_ID_PATTERN = re.compile(r"^[a-z0-9_]+$")

# The synthetic identity of the bad_deploy scenario. It must match the
# registry entry in scenarios/bad_deploy.yaml exactly: the scenario never
# probes a real service.
SYNTHETIC_SERVICE_NAME = "smoke-bad-deploy-demo"
SYNTHETIC_ENVIRONMENT = "demo"

# The collector that receives the ticket webhook. `--verify` needs it to
# prove the ticket lifecycle actually happened.
DEFAULT_COLLECTOR_URL = "http://alert-collector:8099"
COLLECTOR_URL_ENV = "SCENARIO_COLLECTOR_URL"

# Upper bound for the auto-resolve threshold the runner is willing to drive.
# Settings allows any non-negative value; an unbounded value would mean an
# unbounded number of detection runs.
MAX_AUTO_RESOLVE_CLEARS = 10

# Overall deadline for one verification run.
VERIFY_TIMEOUT_SECONDS = 120.0
COLLECTOR_TIMEOUT_SECONDS = 10.0
# Upper bound on the collector events one verification inspects.
MAX_COLLECTOR_EVENTS = 500
# The collector reports how many stored lines it could not parse.
SKIPPED_EVENTS_HEADER = "X-Skipped-Events"
# A base-10 non-negative integer: "0", "12". Nothing else is accepted.
SKIPPED_EVENTS_PATTERN = re.compile(r"^[0-9]+$")

# Metric contract (docs/metric-taxonomy.md, FROZEN). Used only to validate the
# generated data; the API itself does not enforce metric names.
METRIC_UNITS = {
    "http_requests_total": "count",
    "http_request_duration_ms": "ms",
    "db_pool_used": "connections",
    "db_pool_max": "connections",
    "smoke_check_failed": "boolean",
}


class ScenarioError(RuntimeError):
    """Raised for an invalid scenario, invalid window, or failed ingestion."""


@dataclass(frozen=True)
class Scenario:
    id: str
    description: str
    duration_seconds: int
    seed: int
    service_name: str
    environment: str
    ground_truth: dict[str, Any]
    telemetry: dict[str, Any]
    expected: dict[str, Any]


@dataclass(frozen=True)
class GeneratedTelemetry:
    scenario: Scenario
    seed: int
    base_time: datetime
    window_from: datetime
    window_to: datetime
    run_id: str
    logs: list[dict[str, Any]]
    metrics: list[dict[str, Any]]
    deployments: list[dict[str, Any]]
    aggregates: dict[str, Any]
    recovery_metrics: list[dict[str, Any]]


# --- scenario loading -------------------------------------------------------


def scenario_path(scenario_id: str, scenarios_dir: Path | None = None) -> Path:
    """Resolve a scenario id to a file inside the scenarios directory.

    The id is an allowlisted token and the resolved path must stay under the
    scenarios directory, so no argument can read a YAML file elsewhere.
    """

    if not SCENARIO_ID_PATTERN.match(scenario_id):
        raise ScenarioError(
            f"invalid scenario id {scenario_id!r}: only [a-z0-9_] is allowed"
        )
    directory = (scenarios_dir or SCENARIOS_DIR).resolve()
    path = (directory / f"{scenario_id}.yaml").resolve()
    if path.parent != directory:
        raise ScenarioError(
            f"scenario id {scenario_id!r} escapes the scenarios directory"
        )
    return path


def _local_only_base_url(base_url: str) -> None:
    """Reject any base URL that is not local to this machine.

    The scenario registry is parsed from a file an operator may edit, so it
    must never be able to point the runner at a public or pilot host.
    """

    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https"):
        raise ScenarioError(
            f"base_url must use http or https (got {parts.scheme!r})"
        )
    if parts.username or parts.password or "@" in parts.netloc:
        raise ScenarioError("base_url must not contain userinfo")
    host = (parts.hostname or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and address.is_loopback:
        return
    if host.endswith(".invalid"):
        # Reserved TLD (RFC 2606): guaranteed never to resolve.
        return
    raise ScenarioError(
        f"base_url must point at a local-only host "
        f"(localhost, loopback, or a reserved .invalid name); got {host!r}"
    )


def _bad_deploy_registry(raw: dict[str, Any], path: Path) -> Any:
    """Parse the bad_deploy registry through the real smoke registry loader.

    The scenario file doubles as a local-only smoke registry, so it is
    validated by the same models the API uses - including the mandatory
    content assertion - instead of a hand-rolled subset.
    """

    try:
        from app.smoke.registry import (
            ServiceTier,
            SmokeRegistryError,
            parse_registry,
        )
    except ImportError:  # pragma: no cover - environment guard
        raise ScenarioError(
            "the smoke registry models are unavailable; run the scenario "
            "through the API image"
        ) from None

    services = raw.get("services")
    if not isinstance(services, list) or len(services) != 1:
        raise ScenarioError("bad_deploy must declare exactly one local service")
    try:
        registry = parse_registry(
            yaml.safe_dump({"services": services}, sort_keys=False),
            source=str(path),
        )
    except SmokeRegistryError as exc:
        raise ScenarioError(f"invalid smoke registry in {path}: {exc}") from None

    service = registry.services[0]
    if service.name != SYNTHETIC_SERVICE_NAME:
        raise ScenarioError(
            f"bad_deploy must declare the synthetic service "
            f"{SYNTHETIC_SERVICE_NAME!r} (got {service.name!r})"
        )
    if service.environment != SYNTHETIC_ENVIRONMENT:
        raise ScenarioError(
            f"bad_deploy must declare the synthetic environment "
            f"{SYNTHETIC_ENVIRONMENT!r} (got {service.environment!r})"
        )
    if service.tier is not ServiceTier.CRITICAL:
        raise ScenarioError("bad_deploy must declare a critical tier")
    if len(service.checks) != 1:
        raise ScenarioError("bad_deploy must declare exactly one smoke check")
    _local_only_base_url(service.base_url)
    return service


def load_scenario(
    scenario_id: str, scenarios_dir: Path | None = None
) -> Scenario:
    """Load and validate one scenario YAML file."""

    path = scenario_path(scenario_id, scenarios_dir)
    if not path.is_file():
        raise ScenarioError(f"scenario file not found: {path}")

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:  # pragma: no cover - defensive
        raise ScenarioError(f"invalid YAML in {path}: {exc}") from None

    if not isinstance(raw, dict):
        raise ScenarioError(f"{path} must contain a YAML mapping")

    # bad_deploy doubles as a local-only smoke registry. Keeping the synthetic
    # service in this scenario-owned file lets detection load the real tier and
    # check contract without adding fake services to config/services.yaml.
    if scenario_id == "bad_deploy" and "services" in raw:
        service = _bad_deploy_registry(raw, path)
        check = service.checks[0]
        raw = {
            "id": "bad_deploy",
            "description": "Synthetic deployment followed by smoke failures and recovery",
            "duration_seconds": 300,
            "seed": 11,
            "service": {
                "name": service.name,
                "environment": service.environment,
            },
            "ground_truth": {
                "root_cause": "bad_deployment",
                "affected_service": service.name,
            },
            "telemetry": {
                "check": check.name,
                "tier": service.tier.value,
                "failure_count": 2,
                "failure_reason": "bad_status",
                "failure_status": 500,
                "pass_status": 200,
                "version": "bad-deploy-v2",
            },
            "expected": {
                "incident_rule": "smoke_check_failed",
                "evidence_types": ["metric", "deployment"],
            },
        }

    for key in ("id", "description", "duration_seconds", "ground_truth", "telemetry"):
        if key not in raw:
            raise ScenarioError(f"{path} is missing required key {key!r}")

    if raw["id"] != scenario_id:
        raise ScenarioError(
            f"{path} declares id {raw['id']!r}, expected {scenario_id!r}"
        )

    duration = raw["duration_seconds"]
    if not isinstance(duration, int) or isinstance(duration, bool) or duration <= 0:
        raise ScenarioError("duration_seconds must be a positive integer")

    service = raw.get("service") or {}
    service_name = service.get("name")
    environment = service.get("environment")
    if not isinstance(service_name, str) or not service_name:
        raise ScenarioError("service.name is required")
    if not isinstance(environment, str) or not environment:
        raise ScenarioError("service.environment is required")

    ground_truth = raw["ground_truth"]
    if not isinstance(ground_truth, dict):
        raise ScenarioError("ground_truth must be a mapping")
    root_cause = ground_truth.get("root_cause")
    affected_service = ground_truth.get("affected_service")
    if not isinstance(root_cause, str) or not root_cause:
        raise ScenarioError("ground_truth.root_cause is required")
    if affected_service != service_name:
        raise ScenarioError(
            "ground_truth.affected_service must match service.name"
        )

    telemetry = raw["telemetry"]
    if not isinstance(telemetry, dict):
        raise ScenarioError("telemetry must be a mapping")
    if scenario_id == "bad_deploy":
        required = (
            "check",
            "tier",
            "failure_count",
            "failure_reason",
            "failure_status",
            "pass_status",
            "version",
        )
        for key in required:
            if key not in telemetry:
                raise ScenarioError(f"telemetry.{key} is required")
        if telemetry["tier"] != "critical":
            raise ScenarioError("bad_deploy telemetry.tier must be critical")
        if telemetry["failure_count"] != 2:
            raise ScenarioError("bad_deploy failure_count must match critical threshold 2")
    else:
        required = ("request_rate", "db_pool_max", "db_pool_used_ratio", "error_type")
        for key in required:
            if key not in telemetry:
                raise ScenarioError(f"telemetry.{key} is required")
        if float(telemetry["request_rate"]) <= 0:
            raise ScenarioError("telemetry.request_rate must be positive")
        if float(telemetry["db_pool_max"]) <= 0:
            raise ScenarioError("telemetry.db_pool_max must be positive")
        ratio = float(telemetry["db_pool_used_ratio"])
        if not 0 < ratio <= 1:
            raise ScenarioError("telemetry.db_pool_used_ratio must be in (0, 1]")

    seed = raw.get("seed")
    if seed is None:
        seed = 0
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ScenarioError("seed must be an integer")

    expected = raw.get("expected") or {}
    if not isinstance(expected, dict):
        raise ScenarioError("expected must be a mapping")

    return Scenario(
        id=raw["id"],
        description=str(raw["description"]),
        duration_seconds=duration,
        seed=seed,
        service_name=service_name,
        environment=environment,
        ground_truth=dict(ground_truth),
        telemetry=dict(telemetry),
        expected=dict(expected),
    )


# --- deterministic generation ----------------------------------------------


def _iso(value: datetime) -> str:
    """Serialize a datetime as UTC ISO-8601 with millisecond precision."""

    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def build_run_id(scenario_id: str, seed: int, base_time: datetime) -> str:
    """Deterministic run id derived from scenario, seed, and base time."""

    material = "|".join(
        (
            scenario_id,
            str(seed),
            base_time.astimezone(timezone.utc).isoformat(),
        )
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return f"run-{digest[:16]}"


def _error_indices(rng: Any, request_count: int, target_errors: int) -> set[int]:
    """Pick error request indices, skewed towards the saturated tail.

    The 0–40% segment gets 15% of errors, 40–80% gets 35%, and the final 20%
    gets 50%, so the 5xx rate rises as the pool approaches 100%.
    """

    bounds = ((0.0, 0.4), (0.4, 0.8), (0.8, 1.0))
    shares = (0.15, 0.35)
    chosen: list[int] = []
    remaining = target_errors
    for index, (low, high) in enumerate(bounds):
        if index == len(bounds) - 1:
            take = remaining
        else:
            take = int(round(target_errors * shares[index]))
        remaining -= take
        start = int(request_count * low)
        end = request_count if index == len(bounds) - 1 else int(request_count * high)
        pool = list(range(start, end))
        take = max(0, min(take, len(pool)))
        chosen.extend(rng.sample(pool, take))

    if len(chosen) < target_errors:
        taken = set(chosen)
        filler = [index for index in range(request_count) if index not in taken]
        chosen.extend(rng.sample(filler, target_errors - len(chosen)))

    return set(chosen)


def _pool_ratio(progress: float, peak_ratio: float) -> float:
    """Pool utilisation ramps from 35% of capacity to ``peak_ratio``."""

    return 0.35 + (peak_ratio - 0.35) * max(0.0, min(1.0, progress))


def _generate_bad_deploy(
    scenario: Scenario,
    *,
    seed: int | None,
    base_time: datetime,
    duration_seconds: int | None,
) -> GeneratedTelemetry:
    if base_time.tzinfo is None:
        raise ScenarioError("base_time must be timezone-aware (UTC)")
    duration = duration_seconds or scenario.duration_seconds
    if duration <= 0:
        raise ScenarioError("duration_seconds must be a positive integer")
    base_time = base_time.astimezone(timezone.utc).replace(microsecond=0)
    window_from = base_time - timedelta(seconds=duration)
    run_seed = scenario.seed if seed is None else seed
    telemetry = scenario.telemetry
    run_id = build_run_id(scenario.id, run_seed, base_time)
    deployed_at = window_from + timedelta(seconds=30)
    failure_start = deployed_at + timedelta(seconds=60)
    recovery_at = base_time - timedelta(seconds=30)
    common = {
        "service_name": scenario.service_name,
        "environment": scenario.environment,
        "metric_name": "smoke_check_failed",
        "unit": METRIC_UNITS["smoke_check_failed"],
    }
    failures = [
        {
            **common,
            "value": 1,
            "recorded_at": _iso(failure_start + timedelta(seconds=30 * index)),
            "labels": {
                "check": str(telemetry["check"]),
                "status_code": str(telemetry["failure_status"]),
                "duration_ms": "12",
                "reason": str(telemetry["failure_reason"]),
            },
        }
        for index in range(int(telemetry["failure_count"]))
    ]
    recovery = {
        **common,
        "value": 0,
        "recorded_at": _iso(recovery_at),
        "labels": {
            "check": str(telemetry["check"]),
            "status_code": str(telemetry["pass_status"]),
            "duration_ms": "8",
            "reason": "",
        },
    }
    deployment = {
        "service_name": scenario.service_name,
        "environment": scenario.environment,
        "version": str(telemetry["version"]),
        "deployed_at": _iso(deployed_at),
        "metadata": {"source": "scenario", "scenario": scenario.id, "run_id": run_id},
    }
    return GeneratedTelemetry(
        scenario=scenario,
        seed=run_seed,
        base_time=base_time,
        window_from=window_from,
        window_to=base_time,
        run_id=run_id,
        logs=[],
        metrics=failures,
        deployments=[deployment],
        aggregates={
            "metric_points": len(failures),
            "log_events": 0,
            "deployment_events": 1,
            "failure_count": len(failures),
            "recovery_metric_points": 1,
        },
        recovery_metrics=[recovery],
    )


def generate_telemetry(
    scenario: Scenario,
    *,
    seed: int | None = None,
    base_time: datetime,
    duration_seconds: int | None = None,
) -> GeneratedTelemetry:
    """Generate deterministic payloads for one scenario run.

    No wall-clock call is made here: every timestamp is derived from
    ``base_time`` and ``duration_seconds``. All timestamps fall inside
    ``[base_time - duration, base_time]`` (both bounds inclusive).
    """

    if scenario.id == "bad_deploy":
        return _generate_bad_deploy(
            scenario,
            seed=seed,
            base_time=base_time,
            duration_seconds=duration_seconds,
        )
    if base_time.tzinfo is None:
        raise ScenarioError("base_time must be timezone-aware (UTC)")

    duration = (
        duration_seconds if duration_seconds is not None else scenario.duration_seconds
    )
    if not isinstance(duration, int) or isinstance(duration, bool) or duration <= 0:
        raise ScenarioError("duration_seconds must be a positive integer")

    base_time = base_time.astimezone(timezone.utc).replace(microsecond=0)
    window_from = base_time - timedelta(seconds=duration)
    window_to = base_time
    span = float(duration)

    run_seed = scenario.seed if seed is None else seed
    rng = random.Random(run_seed)

    service = scenario.service_name
    environment = scenario.environment
    telemetry = scenario.telemetry
    route = str(telemetry.get("route", "/api/checkout"))
    method = str(telemetry.get("method", "POST")).upper()
    error_type = str(telemetry["error_type"])
    db_pool_max = float(telemetry["db_pool_max"])
    peak_ratio = float(telemetry["db_pool_used_ratio"])
    request_rate = float(telemetry["request_rate"])

    request_count = max(20, int(round(request_rate * span)))
    if request_count > MAX_REQUESTS:
        raise ScenarioError(
            f"scenario would generate {request_count} requests; the safety "
            f"limit is {MAX_REQUESTS}"
        )

    target_errors = int(round(request_count * (0.15 + rng.random() * 0.10)))
    target_errors = max(target_errors, math.floor(0.10 * request_count) + 1, 1)
    target_errors = min(target_errors, request_count - 1)
    error_indices = _error_indices(rng, request_count, target_errors)

    step = span / request_count
    metrics: list[dict[str, Any]] = []
    durations: list[float] = []
    error_count = 0

    for index in range(request_count):
        progress = index / (request_count - 1) if request_count > 1 else 1.0
        offset = (index + 0.5) * step + (rng.random() - 0.5) * step * 0.4
        recorded_at = window_from + timedelta(seconds=offset)
        if recorded_at < window_from:
            recorded_at = window_from
        if recorded_at > window_to:
            recorded_at = window_to

        is_error = index in error_indices
        status_class = "5xx" if is_error else "2xx"
        if is_error:
            error_count += 1

        metrics.append(
            {
                "service_name": service,
                "environment": environment,
                "metric_name": "http_requests_total",
                "value": 1.0,
                "unit": METRIC_UNITS["http_requests_total"],
                "recorded_at": _iso(recorded_at),
                "labels": {
                    "route": route,
                    "method": method,
                    "status_class": status_class,
                },
            }
        )

        latency = (
            120.0
            + 260.0 * rng.random()
            + (progress**2) * 3200.0
            + (rng.random() ** 4) * 900.0
            + (400.0 if is_error else 0.0)
        )
        latency = round(latency, 1)
        durations.append(latency)
        metrics.append(
            {
                "service_name": service,
                "environment": environment,
                "metric_name": "http_request_duration_ms",
                "value": latency,
                "unit": METRIC_UNITS["http_request_duration_ms"],
                "recorded_at": _iso(recorded_at),
                "labels": {"route": route},
            }
        )

    pool_samples = max(5, min(60, duration // 5))
    for sample in range(pool_samples):
        progress = (sample + 1) / pool_samples
        ratio = _pool_ratio(progress, peak_ratio)
        used = (
            db_pool_max
            if sample == pool_samples - 1
            else round(db_pool_max * ratio, 1)
        )
        recorded_at = window_from + timedelta(seconds=span * progress)
        if sample == pool_samples - 1:
            recorded_at = window_to
        for metric_name, value in (
            ("db_pool_used", float(used)),
            ("db_pool_max", db_pool_max),
        ):
            metrics.append(
                {
                    "service_name": service,
                    "environment": environment,
                    "metric_name": metric_name,
                    "value": value,
                    "unit": METRIC_UNITS[metric_name],
                    "recorded_at": _iso(recorded_at),
                    "labels": {},
                }
            )

    log_count = max(5, min(20, int(round(request_count * 0.01))))
    logs: list[dict[str, Any]] = []
    for index in range(log_count):
        frac = 0.60 + 0.35 * ((index + 0.5) / log_count)
        occurred_at = window_from + timedelta(seconds=span * frac)
        if occurred_at > window_to:
            occurred_at = window_to
        used = round(db_pool_max * _pool_ratio(frac, peak_ratio), 1)
        severity = "critical" if frac >= 0.80 else "error"
        logs.append(
            {
                "service_name": service,
                "environment": environment,
                "occurred_at": _iso(occurred_at),
                "severity": severity,
                "message": (
                    f"{error_type} acquiring database connection for {route}"
                    f" (pool {used:g}/{db_pool_max:g})"
                ),
                "trace_id": f"trace-{run_seed}-{index:03d}",
                "attributes": {
                    "error_type": error_type,
                    "route": route,
                    "pool_used": used,
                    "pool_max": db_pool_max,
                },
            }
        )

    ordered_durations = sorted(durations)
    rank = math.ceil(0.95 * len(ordered_durations))
    p95 = ordered_durations[rank - 1]
    max_used = max(
        point["value"]
        for point in metrics
        if point["metric_name"] == "db_pool_used"
    )
    max_capacity = max(
        point["value"]
        for point in metrics
        if point["metric_name"] == "db_pool_max"
    )
    metric_ratio = round(max_used / max_capacity, 4) if max_capacity else 0.0

    aggregates = {
        "metric_points": len(metrics),
        "log_events": len(logs),
        "request_count": request_count,
        "error_count": error_count,
        "error_rate": round(error_count / request_count, 4),
        "p95_latency_ms": round(p95, 1),
        "max_pool_ratio": metric_ratio,
        "connection_timeout_logs": sum(
            1
            for event in logs
            if event["attributes"].get("error_type") == error_type
        ),
    }

    return GeneratedTelemetry(
        scenario=scenario,
        seed=run_seed,
        base_time=base_time,
        window_from=window_from,
        window_to=window_to,
        run_id=build_run_id(scenario.id, run_seed, base_time),
        logs=logs,
        metrics=metrics,
        deployments=[],
        aggregates=aggregates,
        recovery_metrics=[],
    )


# --- HTTP ingestion ---------------------------------------------------------


def _post_json(
    client: Any,
    url: str,
    payload: dict[str, Any],
    *,
    expected_status: int = 200,
    headers: dict[str, str] | None = None,
) -> tuple[dict[str, Any], int]:
    try:
        response = client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise ScenarioError(f"POST {url} failed: {exc}") from None

    if response.status_code != expected_status:
        body = response.text[:800]
        raise ScenarioError(
            f"POST {url} returned HTTP {response.status_code}: {body}"
        )
    try:
        return response.json(), response.status_code
    except ValueError:
        raise ScenarioError(f"POST {url} returned a non-JSON response") from None


def _ingest_batch(
    client: Any,
    url: str,
    envelope_key: str,
    items: Sequence[dict[str, Any]],
    batch_max: int,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    accepted = 0
    rejected = 0
    requests_made = 0
    errors: list[dict[str, Any]] = []

    for start in range(0, len(items), batch_max):
        chunk = list(items[start : start + batch_max])
        body, _ = _post_json(client, url, {envelope_key: chunk}, headers=headers)
        requests_made += 1
        accepted += int(body.get("accepted", 0))
        rejected += int(body.get("rejected", 0))
        errors.extend(body.get("errors", []))

    if rejected:
        raise ScenarioError(
            f"{url} rejected {rejected} generated item(s); first errors: "
            f"{json.dumps(errors[:3])}"
        )

    return {
        "accepted": accepted,
        "rejected": rejected,
        "requests": requests_made,
        "errors": errors[:3],
    }


def ingest_metrics(
    client: Any,
    metrics: Sequence[dict[str, Any]],
    *,
    api_url: str = DEFAULT_API_URL,
    batch_max: int = DEFAULT_BATCH_MAX,
    ingest_key: str | None = None,
) -> dict[str, Any]:
    headers = {"X-Ingest-Key": ingest_key} if ingest_key else None
    return _ingest_batch(
        client,
        f"{api_url.rstrip('/')}/api/v1/telemetry/metrics",
        "points",
        metrics,
        batch_max,
        headers=headers,
    )


def ingest(
    client: Any,
    generated: GeneratedTelemetry,
    *,
    api_url: str = DEFAULT_API_URL,
    batch_max: int = DEFAULT_BATCH_MAX,
    ingest_key: str | None = None,
) -> dict[str, Any]:
    """Ingest generated payloads using an httpx-compatible client.

    ``client`` may be :class:`httpx.Client` or Starlette's ``TestClient``.
    ``ingest_key`` is forwarded as the ``X-Ingest-Key`` header when the API
    has ``INGEST_API_KEY`` configured; leave it ``None`` (default) for an
    API that runs with ingest auth off.
    """

    if batch_max < 1:
        raise ScenarioError("batch_max must be positive")

    headers = {"X-Ingest-Key": ingest_key} if ingest_key else None
    base = api_url.rstrip("/")
    log_summary = _ingest_batch(
        client,
        f"{base}/api/v1/telemetry/logs",
        "events",
        generated.logs,
        batch_max,
        headers=headers,
    )
    metric_summary = ingest_metrics(
        client,
        generated.metrics,
        api_url=base,
        batch_max=batch_max,
        ingest_key=ingest_key,
    )

    deployment_summary: dict[str, Any] = {
        "accepted": 0,
        "rejected": 0,
        "requests": 0,
        "errors": [],
    }
    for deployment in generated.deployments:
        _post_json(
            client,
            f"{base}/api/v1/deployments",
            deployment,
            expected_status=201,
            headers=headers,
        )
        deployment_summary["accepted"] += 1
        deployment_summary["requests"] += 1

    return {
        "logs": log_summary,
        "metrics": metric_summary,
        "deployments": deployment_summary,
    }


# --- cleanup ----------------------------------------------------------------


def _operator_headers() -> dict[str, str] | None:
    key = os.environ.get("OPERATOR_API_KEY", "").strip()
    return {"X-Operator-Key": key} if key else None


def _resolve_collector_url(explicit: str | None = None) -> str | None:
    """Base URL of the local collector that receives the ticket webhook."""

    value = (explicit or "").strip() or os.environ.get(COLLECTOR_URL_ENV, "").strip()
    return value.rstrip("/") or None


def _require_collector_url(explicit: str | None = None) -> str:
    url = _resolve_collector_url(explicit)
    if not url:
        raise ScenarioError(
            "--verify requires the collector URL: pass --collector-url or set "
            f"{COLLECTOR_URL_ENV}"
        )
    return url


def _auto_resolve_threshold() -> int:
    """Number of clear detection runs the runner drives.

    The value comes from the API settings - the same source the API uses -
    so the runner and the API cannot disagree. The upper bound keeps the
    verification loop finite.
    """

    try:
        from app.core.config import get_settings
    except ImportError:  # pragma: no cover - environment guard
        raise ScenarioError(
            "the API settings are unavailable; run the scenario through the "
            "API image"
        ) from None
    except Exception as exc:  # pragma: no cover - defensive
        raise ScenarioError(f"the API settings could not be read: {exc}") from None
    threshold = int(get_settings().detection_auto_resolve_clears)
    if threshold < 1 or threshold > MAX_AUTO_RESOLVE_CLEARS:
        raise ScenarioError(
            f"detection_auto_resolve_clears must be between 1 and "
            f"{MAX_AUTO_RESOLVE_CLEARS} (got {threshold})"
        )
    return threshold


def _check_skipped_events(response: httpx.Response) -> None:
    """Fail closed when the collector skipped corrupt events.

    The collector reports how many stored lines it could not parse through
    the ``X-Skipped-Events`` header. A non-zero count means the event history
    is incomplete, so the body cannot be trusted: a missing event would look
    like a clean ticket lifecycle. A missing header means zero, for
    compatibility with a collector that does not report the count.
    """

    raw = response.headers.get(SKIPPED_EVENTS_HEADER)
    if raw is None:
        return
    text = raw.strip()
    if not SKIPPED_EVENTS_PATTERN.match(text):
        raise ScenarioError(
            f"collector returned a malformed {SKIPPED_EVENTS_HEADER} header "
            f"({raw!r}): the event store may be corrupt"
        )
    skipped = int(text)
    if skipped:
        raise ScenarioError(
            f"collector skipped {skipped} corrupt event(s): the ticket "
            "history is incomplete"
        )


def _collector_events(
    collector_url: str,
    *,
    collector_client: Any | None = None,
    timeout: float = COLLECTOR_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    """Read the ticket events the collector recorded.

    The response is bounded: only the last ``MAX_COLLECTOR_EVENTS`` events are
    considered, so a collector with a long history cannot grow the request
    without limit.
    """

    url = f"{collector_url.rstrip('/')}/events"
    try:
        if collector_client is None:
            with httpx.Client(timeout=timeout) as own_client:
                response = own_client.get(url)
        else:
            response = collector_client.get(url)
    except httpx.HTTPError as exc:
        raise ScenarioError(f"collector GET {url} failed: {exc}") from None

    if response.status_code != 200:
        raise ScenarioError(
            f"collector GET {url} returned HTTP {response.status_code}"
        )
    _check_skipped_events(response)
    try:
        body = response.json()
    except ValueError:
        raise ScenarioError(f"collector GET {url} returned a non-JSON body") from None
    if not isinstance(body, dict) or not isinstance(body.get("events"), list):
        raise ScenarioError(
            f"collector GET {url} must return {{'events': [...]}}"
        )
    events = [item for item in body["events"] if isinstance(item, dict)]
    return events[-MAX_COLLECTOR_EVENTS:]


def _verify_ticket_events(
    events: list[dict[str, Any]], incident_id: str
) -> list[dict[str, Any]]:
    """Check the ticket lifecycle the collector recorded for one incident."""

    related = [
        event
        for event in events
        if str(event.get("incident_id") or "") == str(incident_id)
    ]
    if not related:
        raise ScenarioError(
            f"the collector recorded no ticket events for incident {incident_id}"
        )

    names = [str(event.get("event") or "") for event in related]
    if names.count("create") != 1:
        raise ScenarioError(
            f"the collector recorded {names.count('create')} create events for "
            f"incident {incident_id}, expected exactly one"
        )
    if names.count("resolve") < 1:
        raise ScenarioError(
            f"the collector recorded no resolve event for incident {incident_id}"
        )
    if names[0] != "create":
        raise ScenarioError(
            f"the first ticket event for incident {incident_id} is {names[0]!r}, "
            "expected 'create'"
        )
    if names[-1] != "resolve":
        raise ScenarioError(
            f"the last ticket event for incident {incident_id} is {names[-1]!r}, "
            "expected 'resolve'"
        )

    keys = {str(event.get("idempotency_key") or "") for event in related}
    if len(keys) != 1 or not next(iter(keys)):
        raise ScenarioError(
            f"the ticket events for incident {incident_id} do not share one "
            "non-empty idempotency_key"
        )
    return related


def verify_bad_deploy(
    client: Any,
    generated: GeneratedTelemetry,
    *,
    api_url: str,
    ingest_key: str | None,
    collector_url: str | None = None,
    collector_client: Any | None = None,
) -> dict[str, Any]:
    """Prove the whole bad_deploy path end to end.

    The verification only succeeds when the API produced a deployment-backed
    investigation, the incident was linked to a ticket, and the collector
    recorded exactly one create and at least one resolve for that incident.
    """

    if generated.scenario.id != "bad_deploy":
        raise ScenarioError("--verify is only supported for bad_deploy")
    base = api_url.rstrip("/")
    collector = _require_collector_url(collector_url)
    threshold = _auto_resolve_threshold()
    started = time.monotonic()

    def check_deadline() -> None:
        if time.monotonic() - started > VERIFY_TIMEOUT_SECONDS:
            raise ScenarioError(
                f"verification exceeded {VERIFY_TIMEOUT_SECONDS:.0f}s"
            )

    detection_body = {
        "service_name": generated.scenario.service_name,
        "environment": generated.scenario.environment,
        "from": _iso(generated.window_from),
        "to": generated.metrics[-1]["recorded_at"],
    }
    detected, _ = _post_json(
        client,
        f"{base}/api/v1/detection/run",
        detection_body,
        headers=_operator_headers(),
    )
    smoke = next(
        (item for item in detected.get("results", []) if item.get("rule") == "smoke_check_failed"),
        None,
    )
    if smoke is None or smoke.get("action") != "created" or not smoke.get("incident_id"):
        raise ScenarioError(f"bad_deploy did not create smoke incident: {smoke}")
    incident_id = smoke["incident_id"]
    investigation, _ = _post_json(
        client,
        f"{base}/api/v1/incidents/{incident_id}/investigations",
        {},
        expected_status=202,
        headers=_operator_headers(),
    )
    detail_url = f"{base}/api/v1/investigations/{investigation['id']}"
    detail: dict[str, Any] = {}
    while True:
        response = client.get(detail_url)
        if response.status_code != 200:
            raise ScenarioError(f"GET {detail_url} returned HTTP {response.status_code}")
        detail = response.json()
        if detail.get("status") in ("completed", "failed"):
            break
        check_deadline()
        time.sleep(0.2)
    if detail.get("status") != "completed":
        raise ScenarioError(f"mock investigation failed: {detail.get('error_code')}")
    evidence = detail.get("evidence") or []
    if not any(item.get("type") == "deployment" for item in evidence):
        raise ScenarioError(
            "the investigation carries no deployment evidence: the bad deploy "
            "was not correlated with the incident"
        )
    ingest_metrics(
        client,
        generated.recovery_metrics,
        api_url=base,
        ingest_key=ingest_key,
    )
    clear_body = {**detection_body, "to": _iso(generated.window_to)}
    clear_result = None
    for _ in range(threshold):
        check_deadline()
        clear_result, _ = _post_json(
            client,
            f"{base}/api/v1/detection/run",
            clear_body,
            headers=_operator_headers(),
        )
    resolved = next(
        (item for item in clear_result.get("results", []) if item.get("rule") == "smoke_check_failed"),
        None,
    )
    if resolved is None or resolved.get("action") != "auto_resolved":
        raise ScenarioError(f"bad_deploy did not auto-resolve: {resolved}")
    incident_response = client.get(f"{base}/api/v1/incidents/{incident_id}")
    if incident_response.status_code != 200:
        raise ScenarioError("resolved incident could not be read")
    incident = incident_response.json()
    if incident.get("status") != "resolved":
        raise ScenarioError(f"incident status is {incident.get('status')!r}, expected resolved")
    ticket_id = incident.get("ticket_id")
    if not isinstance(ticket_id, str) or not ticket_id.strip():
        raise ScenarioError(
            f"incident {incident_id} has no ticket_id: the ticket provider "
            "did not deliver a ticket"
        )

    events = _collector_events(collector, collector_client=collector_client)
    related = _verify_ticket_events(events, incident_id)

    return {
        "incident_id": incident_id,
        "investigation_id": investigation["id"],
        "ticket_id": ticket_id,
        "clear_cycles": threshold,
        "ticket_events": len(related),
        "status": "resolved",
    }


def cleanup_run(
    scenario: Scenario, *, window_from: datetime, window_to: datetime
) -> dict[str, Any]:
    """Delete only this run's telemetry rows.

    Deletion scope is the scenario's ``(service_name, environment)`` **and** the
    explicit ``[window_from, window_to]`` window. Incidents, investigations, and
    the service row are never removed here.
    """

    if window_from is None or window_to is None:
        raise ScenarioError("cleanup needs an explicit from/to window")
    if window_from.tzinfo is None or window_to.tzinfo is None:
        raise ScenarioError("cleanup window must be timezone-aware")
    if window_from >= window_to:
        raise ScenarioError("cleanup window is empty: 'from' must precede 'to'")

    # Imported lazily so generation/ingestion stays free of database access.
    from sqlalchemy import delete, select

    from app.core.database import get_session_factory
    from app.models import DeploymentEvent, MetricPoint, Service, TelemetryEvent

    session_factory = get_session_factory()
    counts = {
        "telemetry_events": 0,
        "metric_points": 0,
        "deployment_events": 0,
    }

    with session_factory() as session:
        service_ids = list(
            session.scalars(
                select(Service.id).where(
                    Service.name == scenario.service_name,
                    Service.environment == scenario.environment,
                )
            )
        )
        if not service_ids:
            return {
                "service": scenario.service_name,
                "environment": scenario.environment,
                "window": {"from": _iso(window_from), "to": _iso(window_to)},
                "deleted": counts,
            }

        targets = (
            ("telemetry_events", TelemetryEvent, TelemetryEvent.occurred_at),
            ("metric_points", MetricPoint, MetricPoint.recorded_at),
            ("deployment_events", DeploymentEvent, DeploymentEvent.deployed_at),
        )
        for label, model, column in targets:
            result = session.execute(
                delete(model).where(
                    model.service_id.in_(service_ids),
                    column >= window_from,
                    column <= window_to,
                )
            )
            counts[label] = int(result.rowcount or 0)
        session.commit()

    return {
        "service": scenario.service_name,
        "environment": scenario.environment,
        "window": {"from": _iso(window_from), "to": _iso(window_to)},
        "deleted": counts,
    }


# --- CLI --------------------------------------------------------------------


def _parse_base_time(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ScenarioError(
            f"--base-time must be ISO-8601 (got {value!r})"
        ) from None
    if parsed.tzinfo is None:
        raise ScenarioError("--base-time must include a timezone (e.g. Z)")
    return parsed.astimezone(timezone.utc).replace(microsecond=0)


def resolve_ingest_key(explicit: str | None = None) -> str | None:
    """Ingest credential for the optional ``X-Ingest-Key`` header.

    Resolution order: ``--ingest-key`` argument, then the ``INGEST_API_KEY``
    environment variable. Empty/unset means "no key" (the API default is
    ingest auth off, so behaviour is unchanged either way).
    """

    value = (explicit or "").strip() or os.environ.get("INGEST_API_KEY", "").strip()
    return value or None


def _build_summary(
    generated: GeneratedTelemetry,
    *,
    ingest_summary: dict[str, Any] | None,
    dry_run: bool,
) -> dict[str, Any]:
    return {
        "scenario": generated.scenario.id,
        "run_id": generated.run_id,
        "seed": generated.seed,
        "service": generated.scenario.service_name,
        "environment": generated.scenario.environment,
        "window": {
            "from": _iso(generated.window_from),
            "to": _iso(generated.window_to),
            "duration_seconds": int(
                (generated.window_to - generated.window_from).total_seconds()
            ),
        },
        "dry_run": dry_run,
        "item_counts": {
            "metric_points": len(generated.metrics),
            "log_events": len(generated.logs),
            "deployment_events": len(generated.deployments),
            "total": (
                len(generated.metrics)
                + len(generated.logs)
                + len(generated.deployments)
            ),
        },
        "aggregates": generated.aggregates,
        "api": ingest_summary,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Generate deterministic demo telemetry for a scenario and ingest it "
            "through the HTTP API (or clean up a previous run)."
        )
    )
    parser.add_argument("scenario", help="scenario id, e.g. db_pool_exhaustion")
    parser.add_argument(
        "--api-url",
        default=os.environ.get("API_BASE_URL", DEFAULT_API_URL),
        help="API base URL (default: env API_BASE_URL or http://localhost:8000)",
    )
    parser.add_argument(
        "--seed", type=int, default=None, help="override the YAML seed"
    )
    parser.add_argument(
        "--base-time",
        default=None,
        help="ISO-8601 UTC window end (default: now, truncated to seconds)",
    )
    parser.add_argument(
        "--duration-seconds",
        type=int,
        default=None,
        help="override the YAML duration (seconds)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true", help="generate only; perform no HTTP calls"
    )
    mode.add_argument(
        "--cleanup",
        action="store_true",
        help="delete this run's telemetry rows (requires explicit --base-time)",
    )
    parser.add_argument("--report", default=None, help="write the JSON summary here")
    parser.add_argument("--verify", action="store_true", help="run bad_deploy API E2E after ingest")
    parser.add_argument(
        "--collector-url",
        default=(os.environ.get(COLLECTOR_URL_ENV) or "").strip().rstrip("/") or None,
        help=(
            "base URL of the local ticket collector (default: env "
            f"{COLLECTOR_URL_ENV}); required for --verify"
        ),
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout")
    parser.add_argument(
        "--ingest-key",
        default=None,
        help=(
            "value for the X-Ingest-Key header (default: env INGEST_API_KEY, "
            "empty when unset)"
        ),
    )
    return parser.parse_args(argv)


def _write_report(path: str, summary: dict[str, Any]) -> None:
    report_path = Path(path)
    if report_path.parent and str(report_path.parent) not in ("", "."):
        report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    try:
        # The collector URL is a runtime requirement, not a parser requirement:
        # the parser must stay usable for --dry-run and for the old scenario.
        # The check runs before any HTTP call, so a missing URL fails fast.
        collector_url = (
            _require_collector_url(args.collector_url) if args.verify else None
        )

        scenario = load_scenario(args.scenario)

        if args.cleanup and args.base_time is None:
            raise ScenarioError(
                "--cleanup requires an explicit --base-time so the run window "
                "is unambiguous"
            )
        if args.base_time is not None:
            base_time = _parse_base_time(args.base_time)
        else:
            base_time = datetime.now(timezone.utc).replace(microsecond=0)

        duration = (
            args.duration_seconds
            if args.duration_seconds is not None
            else scenario.duration_seconds
        )
        if duration <= 0:
            raise ScenarioError("--duration-seconds must be positive")

        window_from = base_time - timedelta(seconds=duration)
        window_to = base_time

        if args.cleanup:
            cleanup = cleanup_run(
                scenario, window_from=window_from, window_to=window_to
            )
            summary = {
                "scenario": scenario.id,
                "run_id": build_run_id(
                    scenario.id,
                    scenario.seed if args.seed is None else args.seed,
                    base_time,
                ),
                "mode": "cleanup",
                "cleanup": cleanup,
            }
            if args.report:
                _write_report(args.report, summary)
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            return 0

        generated = generate_telemetry(
            scenario,
            seed=args.seed,
            base_time=base_time,
            duration_seconds=duration,
        )

        if args.dry_run:
            summary = _build_summary(generated, ingest_summary=None, dry_run=True)
        else:
            # Ingest auth is opt-in: when the API runs with INGEST_API_KEY the
            # same key is picked up from the environment (or --ingest-key).
            ingest_key = resolve_ingest_key(args.ingest_key)
            with httpx.Client(timeout=args.timeout) as client:
                ingest_summary = ingest(
                    client,
                    generated,
                    api_url=args.api_url,
                    ingest_key=ingest_key,
                )
                verification = (
                    verify_bad_deploy(
                        client,
                        generated,
                        api_url=args.api_url,
                        ingest_key=ingest_key,
                        collector_url=collector_url,
                    )
                    if args.verify
                    else None
                )
            summary = _build_summary(
                generated, ingest_summary=ingest_summary, dry_run=False
            )
            if verification is not None:
                summary["verification"] = verification

        if args.report:
            _write_report(args.report, summary)
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0
    except ScenarioError as exc:
        print(
            json.dumps(
                {"error": {"code": "SCENARIO_FAILED", "message": str(exc)}},
                indent=2,
            ),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
