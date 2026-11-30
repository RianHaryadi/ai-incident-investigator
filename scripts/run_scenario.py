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
import json
import math
import os
import random
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

import httpx
import yaml

DEFAULT_API_URL = "http://localhost:8000"
DEFAULT_BATCH_MAX = 500
MAX_REQUESTS = 100_000

SCENARIOS_DIR = Path(__file__).resolve().parents[1] / "scenarios"

# Metric contract (docs/metric-taxonomy.md, FROZEN). Used only to validate the
# generated data; the API itself does not enforce metric names.
METRIC_UNITS = {
    "http_requests_total": "count",
    "http_request_duration_ms": "ms",
    "db_pool_used": "connections",
    "db_pool_max": "connections",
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


# --- scenario loading -------------------------------------------------------


def scenario_path(scenario_id: str, scenarios_dir: Path | None = None) -> Path:
    directory = scenarios_dir or SCENARIOS_DIR
    return directory / f"{scenario_id}.yaml"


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
    for key in ("request_rate", "db_pool_max", "db_pool_used_ratio", "error_type"):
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
    metric_summary = _ingest_batch(
        client,
        f"{base}/api/v1/telemetry/metrics",
        "points",
        generated.metrics,
        batch_max,
        headers=headers,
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
            summary = _build_summary(
                generated, ingest_summary=ingest_summary, dry_run=False
            )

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
