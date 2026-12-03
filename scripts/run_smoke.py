"""Smoke monitoring runner: probe the registry and report to the ingest API.

The runner is deliberately thin: it owns scheduling, the version-change
decision, and the two HTTP calls. Every HTTP outcome is classified by
:mod:`app.smoke.probe`, which is the part with real logic and real tests.

Rules this runner must never break:

* the loop never exits - a failing service, a failing ingest call, or a
  broken registry must not kill the runner;
* the ingest credential is sent only when it is configured, and it is never
  logged;
* a failure is logged as a redacted status/reason pair, never as a response
  body or a request header;
* the first observed version is a baseline, not a deployment; only a
  *change* of version records a deployment event.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

import httpx
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import Settings
from app.smoke.probe import (
    ProbeResult,
    VersionStore,
    heartbeat_point,
    internal_error_result,
    metric_points,
    probe_check,
)
from app.smoke.registry import (
    SmokeCheck,
    SmokeRegistry,
    SmokeService,
    load_registry,
    tier_interval_seconds,
)

METRICS_PATH = "/api/v1/telemetry/metrics"
DEPLOYMENTS_PATH = "/api/v1/deployments"

DEPLOYMENT_SOURCE = "smoke-runner"

DEFAULT_API_URL = "http://api:8000"
DEFAULT_STATE_PATH = "/tmp/smoke-versions.json"
DEFAULT_SLEEP_SECONDS = 5.0


class SmokeRunnerSettings(BaseSettings):
    """The boundary configuration the runner actually needs.

    The runner is a probe-only container: it talks to the ingest API and
    nothing else. Building the application-wide ``Settings`` here would drag
    it through the production validator, which demands a database URL, an
    operator key, LLM credentials and an alert destination - secrets this
    process has no use for and must not be given.

    Defaults are read from the application ``Settings`` field definitions, so
    there is exactly one source of truth for every number.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    smoke_registry_path: str = (
        Settings.model_fields["smoke_registry_path"].default
    )
    smoke_retries: int = Settings.model_fields["smoke_retries"].default
    smoke_retry_delay_seconds: float = (
        Settings.model_fields["smoke_retry_delay_seconds"].default
    )
    smoke_critical_interval_seconds: int = (
        Settings.model_fields["smoke_critical_interval_seconds"].default
    )
    smoke_standard_interval_seconds: int = (
        Settings.model_fields["smoke_standard_interval_seconds"].default
    )
    # The ingest credential is optional: without it the API keeps its local
    # open behaviour.
    ingest_api_key: str | None = Settings.model_fields["ingest_api_key"].default
    # Optional external dead-man endpoint. Empty/unset disables pinging.
    smoke_deadman_url: str | None = None
    smoke_heartbeat_deadman_interval_seconds: int = (
        Settings.model_fields["smoke_heartbeat_deadman_interval_seconds"].default
    )


# Either settings object works: both expose the same attribute names.
RunnerSettings = Settings | SmokeRunnerSettings


def load_smoke_settings() -> SmokeRunnerSettings:
    """Read the runner's own configuration, without the app-wide gate."""

    return SmokeRunnerSettings()


def api_base_url() -> str:
    return (os.environ.get("SMOKE_API_URL") or DEFAULT_API_URL).rstrip("/")


def ingest_headers(ingest_key: str | None) -> dict[str, str]:
    """JSON headers plus the ingest credential when one is configured."""

    headers = {"Content-Type": "application/json"}
    if ingest_key:
        headers["X-Ingest-Key"] = ingest_key
    return headers


DEADMAN_TIMEOUT_SECONDS = 3.0


@dataclass
class CycleThrottle:
    heartbeat_next_at: float = 0.0
    deadman_next_at: float = 0.0


def ping_deadman(client: httpx.Client, url: str | None) -> bool:
    """Best-effort GET; never log URL, query, headers, body, or exception text."""

    if not (url or "").strip():
        return False
    try:
        response = client.get(url, timeout=DEADMAN_TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        print(f"smoke: dead-man failed ({type(exc).__name__})", flush=True)
        return False
    if response.status_code >= 400:
        print(
            f"smoke: dead-man rejected with HTTP {response.status_code}",
            flush=True,
        )
        return False
    return True


def post_metrics(
    client: httpx.Client,
    base_url: str,
    points: Sequence[dict[str, Any]],
    *,
    ingest_key: str | None = None,
) -> bool:
    """POST one metric batch. Never raises; returns whether it was accepted."""

    if not points:
        return False
    try:
        response = client.post(
            f"{base_url}{METRICS_PATH}",
            json={"points": list(points)},
            headers=ingest_headers(ingest_key),
        )
    except httpx.HTTPError as exc:
        print(f"smoke: metric ingest failed ({type(exc).__name__})", flush=True)
        return False
    if response.status_code >= 400:
        print(
            f"smoke: metric ingest rejected with HTTP {response.status_code}",
            flush=True,
        )
        return False
    return True


def post_deployment(
    client: httpx.Client,
    base_url: str,
    service: SmokeService,
    version: str,
    previous_version: str | None,
    *,
    ingest_key: str | None = None,
    deployed_at: datetime | None = None,
) -> bool:
    """Record a version change as a deployment event. Never raises."""

    moment = deployed_at or datetime.now(timezone.utc)
    payload = {
        "service_name": service.name,
        "environment": service.environment,
        "version": version,
        "deployed_at": moment.isoformat().replace("+00:00", "Z"),
        "metadata": {
            "source": DEPLOYMENT_SOURCE,
            "previous_version": previous_version,
        },
    }
    try:
        response = client.post(
            f"{base_url}{DEPLOYMENTS_PATH}",
            json=payload,
            headers=ingest_headers(ingest_key),
        )
    except httpx.HTTPError as exc:
        print(f"smoke: deployment post failed ({type(exc).__name__})", flush=True)
        return False
    if response.status_code >= 400:
        print(
            f"smoke: deployment post rejected with HTTP {response.status_code}",
            flush=True,
        )
        return False
    return True


def _probe(
    client: httpx.Client,
    service: SmokeService,
    check: SmokeCheck,
    settings: RunnerSettings,
) -> ProbeResult:
    return probe_check(
        client,
        service=service,
        check=check,
        retries=settings.smoke_retries,
        retry_delay_seconds=settings.smoke_retry_delay_seconds,
    )


def handle_version(
    client: httpx.Client,
    service: SmokeService,
    check: SmokeCheck,
    result: ProbeResult,
    store: VersionStore,
    base_url: str,
    *,
    ingest_key: str | None = None,
    settings: RunnerSettings,
    recheck: Callable[[], ProbeResult] | None = None,
) -> ProbeResult:
    """Apply the version policy to one probe result.

    * no version in the body -> nothing to do;
    * first version seen -> baseline, stored but not deployed;
    * version changed -> record the deployment, then probe again immediately.
      When the deployment post fails, the stored version is left untouched so
      the next cycle retries it.
    """

    if result.version is None:
        return result
    previous = store.get(service, check)
    if previous is None:
        store.set(service, check, result.version)
        return result
    if previous == result.version:
        return result

    if not post_deployment(
        client,
        base_url,
        service,
        result.version,
        previous,
        ingest_key=ingest_key,
    ):
        # The deployment was not accepted. The stored version stays where it
        # was, so the next cycle sees the same change and retries the
        # deployment instead of silently losing it.
        return result
    store.set(service, check, result.version)
    if recheck is None:
        return result
    return recheck()


def run_read_only_cycle(
    client: httpx.Client,
    registry: SmokeRegistry,
    settings: RunnerSettings,
) -> list[ProbeResult]:
    """Probe every declared check once without state or API side effects."""

    return [
        _probe(client, service, check, settings)
        for service in registry.services
        for check in service.checks
    ]


def _result_line(result: ProbeResult) -> str:
    status = "PASS" if result.passed else "FAIL"
    return (
        f"service={result.service_name} environment={result.environment} "
        f"check={result.check_name} status={status} "
        f"reason={result.reason or '-'} duration_ms={result.duration_ms}"
    )


def run_cycle(
    client: httpx.Client,
    registry: SmokeRegistry,
    settings: RunnerSettings,
    store: VersionStore,
    base_url: str,
    *,
    ingest_key: str | None = None,
    due: dict[tuple[str, str], float] | None = None,
    now: Callable[[], float] = time.monotonic,
    deadman_url: str | None = None,
    throttle: CycleThrottle | None = None,
) -> list[ProbeResult]:
    """Probe every service that is due and report one metric batch.

    ``due`` maps ``(service name, environment)`` to the next probe time. A
    service is probed when no time is recorded yet or when the recorded time
    has passed.

    The heartbeat is emitted for every registry service on every cycle, even
    when nothing was due: liveness of the runner must not depend on the tier
    schedule. A cycle with nothing due therefore posts heartbeat points only.
    """

    schedule = due if due is not None else {}
    cycle_throttle = throttle if throttle is not None else CycleThrottle()
    cycle_now = now()
    interval = float(settings.smoke_heartbeat_deadman_interval_seconds)
    heartbeat_due = cycle_now >= cycle_throttle.heartbeat_next_at
    results: list[ProbeResult] = []

    points: list[dict[str, Any]] = []
    if heartbeat_due:
        points.extend(
            heartbeat_point(
                service_name=service.name, environment=service.environment
            )
            for service in registry.services
        )

    for service in registry.services:
        key = (service.name, service.environment)
        next_at = schedule.get(key)
        service_now = now()
        if next_at is not None and service_now < next_at:
            continue
        schedule[key] = service_now + tier_interval_seconds(service.tier, settings)

        for check in service.checks:
            # Two separate boundaries on purpose. A probe that blows up has no
            # answer, so the check is reported as an internal-error failure
            # rather than silently disappearing from the metric stream. A probe
            # that answered but whose version handling failed still has a real
            # outcome, and dropping it would hide the failure the check just
            # observed.
            try:
                result = _probe(client, service, check, settings)
            except Exception as exc:  # noqa: BLE001 - isolate one check only
                error_type = type(exc).__name__
                print(
                    f"smoke: probe failed service={service.name} "
                    f"environment={service.environment} check={check.name} "
                    f"error={error_type}",
                    flush=True,
                )
                results.append(
                    internal_error_result(
                        service, check, error_type=error_type
                    )
                )
                continue

            try:
                versioned = handle_version(
                    client,
                    service,
                    check,
                    result,
                    store,
                    base_url,
                    ingest_key=ingest_key,
                    settings=settings,
                    recheck=lambda: _probe(client, service, check, settings),
                )
            except Exception as exc:  # noqa: BLE001 - keep the probe result
                print(
                    f"smoke: version handling failed service={service.name} "
                    f"environment={service.environment} check={check.name} "
                    f"error={type(exc).__name__}",
                    flush=True,
                )
                results.append(result)
                continue
            results.append(versioned)

    points.extend(metric_points(results))
    if points:
        metrics_ok = post_metrics(client, base_url, points, ingest_key=ingest_key)
    else:
        metrics_ok = False
    if metrics_ok:
        if heartbeat_due:
            cycle_throttle.heartbeat_next_at = cycle_now + interval
        if (
            (deadman_url or "").strip()
            and cycle_now >= cycle_throttle.deadman_next_at
        ):
            ping_deadman(client, deadman_url)
            cycle_throttle.deadman_next_at = cycle_now + interval
    return results


def run_forever(
    client: httpx.Client,
    registry: SmokeRegistry,
    settings: RunnerSettings,
    store: VersionStore,
    base_url: str,
    *,
    ingest_key: str | None = None,
    sleep_seconds: float = DEFAULT_SLEEP_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    iterations: int | None = None,
) -> None:
    """The runner loop. It never exits because of a failure."""

    due: dict[tuple[str, str], float] = {}
    throttle = CycleThrottle()
    count = 0
    while iterations is None or count < iterations:
        count += 1
        try:
            run_cycle(
                client,
                registry,
                settings,
                store,
                base_url,
                ingest_key=ingest_key,
                due=due,
                deadman_url=getattr(settings, "smoke_deadman_url", None),
                throttle=throttle,
            )
        except Exception as exc:  # noqa: BLE001 - the loop must survive
            print(f"smoke: cycle failed ({type(exc).__name__})", flush=True)
        sleep(sleep_seconds)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Probe the smoke registry and report results to the API."
    )
    parser.add_argument("--api-url", default=api_base_url())
    parser.add_argument("--registry", default=None)
    parser.add_argument(
        "--state",
        default=(
            os.environ.get("SMOKE_VERSION_STATE_PATH") or DEFAULT_STATE_PATH
        ),
        help=(
            "Path of the persistent version state file. Defaults to "
            "$SMOKE_VERSION_STATE_PATH when it is set, otherwise to "
            f"{DEFAULT_STATE_PATH}."
        ),
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single cycle and exit (used by tests and cron).",
    )
    parser.add_argument(
        "--no-ingest",
        action="store_true",
        help="Probe once and print results without API or state writes.",
    )
    args = parser.parse_args(argv)
    if args.no_ingest and not args.once:
        parser.error("--no-ingest requires --once")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = load_smoke_settings()
    try:
        registry = load_registry(args.registry or settings.smoke_registry_path)
    except Exception as exc:  # noqa: BLE001 - report and exit loudly
        print(f"smoke: registry unavailable ({type(exc).__name__})", flush=True)
        return 1

    with httpx.Client(timeout=30.0) as client:
        if args.no_ingest:
            results = run_read_only_cycle(client, registry, settings)
            for result in results:
                print(_result_line(result), flush=True)
            return 0 if all(result.passed for result in results) else 1
        store = VersionStore(Path(args.state))
        if args.once:
            run_cycle(
                client,
                registry,
                settings,
                store,
                args.api_url,
                ingest_key=settings.ingest_api_key,
                deadman_url=getattr(settings, "smoke_deadman_url", None),
                throttle=CycleThrottle(),
            )
            return 0
        run_forever(
            client,
            registry,
            settings,
            store,
            args.api_url,
            ingest_key=settings.ingest_api_key,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
