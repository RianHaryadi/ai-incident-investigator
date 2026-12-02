"""Evidence correlation for detected incidents (T3).

Every linked row is constrained to the incident's service and evaluation
window. Deployments are additionally limited to the configured period *before*
``incident.started_at``. Correlation is explicitly not causal proof and the
stored ``relevance_reason`` says so for deployments.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import DeploymentEvent, Incident, MetricPoint, Service, TelemetryEvent
from app.repositories import detection as repository

RULE_ERROR_RATE = "error_rate_spike"
RULE_DB_POOL = "db_pool_exhaustion"
RULE_LATENCY = "latency_spike"
RULE_DEPLOY_REGRESSION = "deploy_regression"
RULE_SMOKE_CHECK = "smoke_check_failed"

_MESSAGE_PREVIEW = 160


def _clock(value: datetime) -> str:
    """Short UTC clock used in human-readable evidence reasons."""

    return value.astimezone(timezone.utc).strftime("%H:%M:%SZ")


def _distance(value: datetime, anchor: datetime) -> float:
    return abs((value - anchor).total_seconds())


def _number(value: float) -> str:
    return f"{value:.0f}" if float(value).is_integer() else f"{value:.1f}"


def _sort_key(value: datetime, anchor: datetime, identifier: object) -> tuple:
    return (_distance(value, anchor), value, str(identifier))


def _nearest_max(points: Sequence[MetricPoint], ts: datetime) -> MetricPoint | None:
    if not points:
        return None
    return min(points, key=lambda point: _sort_key(point.recorded_at, ts, point.id))


def _human_delta(started_at: datetime, deployed_at: datetime) -> str:
    seconds = int((started_at - deployed_at).total_seconds())
    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds // 60}m"
    if seconds >= 60:
        return f"{seconds / 60:.1f}m"
    return f"{seconds}s"


def _error_rate_metric_candidates(
    session: Session,
    *,
    service_id,
    window_start: datetime,
    window_end: datetime,
) -> list[tuple[MetricPoint, str]]:
    points = repository.metric_points(
        session,
        service_id=service_id,
        metric_names=("http_requests_total",),
        start=window_start,
        end=window_end,
    )
    candidates: list[tuple[MetricPoint, str]] = []
    for point in points:
        route = point.labels.get("route", "unknown")
        status_class = str(point.labels.get("status_class", "")).lower()
        if status_class != "5xx":
            continue
        candidates.append(
            (
                point,
                f"HTTP 5xx increment at {_clock(point.recorded_at)}"
                f" (status_class=5xx, route={route})",
            )
        )
    return candidates


def _metric_candidates(
    session: Session,
    *,
    service_id,
    rule_id: str,
    window_start: datetime,
    window_end: datetime,
    settings: Settings,
) -> list[tuple[MetricPoint, str]]:
    if rule_id == RULE_ERROR_RATE:
        points = repository.metric_points(
            session,
            service_id=service_id,
            metric_names=("http_requests_total", "http_request_duration_ms"),
            start=window_start,
            end=window_end,
        )
        candidates: list[tuple[MetricPoint, str]] = []
        for point in points:
            route = point.labels.get("route", "unknown")
            if point.metric_name == "http_requests_total":
                status_class = str(point.labels.get("status_class", "")).lower()
                if status_class != "5xx":
                    continue
                reason = (
                    f"HTTP 5xx increment at {_clock(point.recorded_at)}"
                    f" (status_class=5xx, route={route})"
                )
            else:
                reason = (
                    f"latency sample {point.value:.0f}ms at"
                    f" {_clock(point.recorded_at)} (route={route})"
                )
            candidates.append((point, reason))
        return candidates

    if rule_id in (RULE_LATENCY, "latency_spike"):
        points = repository.metric_points(
            session,
            service_id=service_id,
            metric_names=("http_request_duration_ms", "http_requests_total"),
            start=window_start,
            end=window_end,
        )
        slowest = sorted(points, key=lambda p: p.value, reverse=True)
        candidates = []
        for point in slowest:
            route = point.labels.get("route", "unknown")
            if point.metric_name == "http_request_duration_ms":
                reason = (
                    f"slowest latency sample {point.value:.0f}ms at"
                    f" {_clock(point.recorded_at)} (route={route})"
                )
            else:
                status_class = str(point.labels.get("status_class", "")).lower()
                reason = (
                    f"request sample at {_clock(point.recorded_at)}"
                    f" (status_class={status_class or 'unknown'}, route={route})"
                )
            candidates.append((point, reason))
        return candidates

    if rule_id in (RULE_DEPLOY_REGRESSION, "deploy_regression"):
        return _error_rate_metric_candidates(
            session,
            service_id=service_id,
            window_start=window_start,
            window_end=window_end,
        )

    if rule_id == RULE_SMOKE_CHECK:
        # Only the failing observations become evidence: a pass is not a cause.
        points = repository.metric_points(
            session,
            service_id=service_id,
            metric_names=("smoke_check_failed",),
            start=window_start,
            end=window_end,
        )
        candidates = []
        for point in points:
            if point.value != 1:
                continue
            check_name = str(point.labels.get("check", "unknown"))
            failure_reason = str(point.labels.get("reason", "unknown"))
            candidates.append(
                (
                    point,
                    f"smoke check '{check_name}' failed at"
                    f" {_clock(point.recorded_at)} (reason={failure_reason})",
                )
            )
        return candidates

    # db_pool_exhaustion: both gauges, with the pool ratio spelled out.
    points = repository.metric_points(
        session,
        service_id=service_id,
        metric_names=("db_pool_used", "db_pool_max"),
        start=window_start,
        end=window_end,
    )
    max_points = [point for point in points if point.metric_name == "db_pool_max"]
    used_points = [point for point in points if point.metric_name == "db_pool_used"]
    candidates = []
    for point in used_points:
        peak_max = _nearest_max(max_points, point.recorded_at)
        if peak_max is not None and peak_max.value > 0:
            ratio = point.value / peak_max.value
            reason = (
                f"pool ratio {ratio:.2f} ({_number(point.value)}/"
                f"{_number(peak_max.value)}) at {_clock(point.recorded_at)}"
            )
        else:
            reason = (
                f"db_pool_used {_number(point.value)} at"
                f" {_clock(point.recorded_at)} (db_pool_max missing)"
            )
        candidates.append((point, reason))
    for point in max_points:
        candidates.append(
            (
                point,
                f"db_pool_max {_number(point.value)} at"
                f" {_clock(point.recorded_at)}",
            )
        )
    return candidates


def _log_reason(event: TelemetryEvent, timeout_error_type: str) -> str:
    preview = event.message[:_MESSAGE_PREVIEW]
    error_type = event.attributes.get("error_type")
    if error_type == timeout_error_type:
        return (
            f"{timeout_error_type} log at {_clock(event.occurred_at)}: {preview}"
        )
    return (
        f"error log at {_clock(event.occurred_at)}"
        f" (severity={event.severity.value}): {preview}"
    )


def _deployment_reason(incident: Incident, deployment: DeploymentEvent) -> str:
    delta = _human_delta(incident.started_at, deployment.deployed_at)
    return (
        f"deployment {deployment.version} {delta} before incident"
        " (correlation, not causal proof)"
    )


def _smoke_deployment_reason(
    incident: Incident, deployment: DeploymentEvent
) -> str:
    """The deployment that preceded the failing smoke check."""

    delta = _human_delta(incident.started_at, deployment.deployed_at)
    return (
        f"last deployment {deployment.version} {delta} before the failed check"
        " (correlation, not causal proof)"
    )


def correlate_evidence(
    session: Session,
    *,
    service: Service,
    incident: Incident,
    rule_id: str,
    window_start: datetime,
    window_end: datetime,
    peak_at: datetime,
    settings: Settings,
    metric_point_ids: tuple[UUID, ...] = (),
    correlate_smoke_deployment: bool = False,
) -> bool:
    """Link missing evidence rows for one incident. Returns True if any added."""

    added = False

    # The smoke streak can start before the detection window, so its evidence
    # window starts at the incident (the streak start), not at the window.
    effective_start = (
        incident.started_at if rule_id == RULE_SMOKE_CHECK else window_start
    )

    metric_candidates = _metric_candidates(
        session,
        service_id=service.id,
        rule_id=rule_id,
        window_start=effective_start,
        window_end=window_end,
        settings=settings,
    )
    if rule_id == RULE_SMOKE_CHECK:
        evidence_ids = set(metric_point_ids)
        metric_candidates = [
            item for item in metric_candidates if item[0].id in evidence_ids
        ]
    metric_candidates.sort(
        key=lambda item: _sort_key(item[0].recorded_at, peak_at, item[0].id)
    )
    metric_remaining = max(
        settings.detection_evidence_metric_limit
        - repository.evidence_count(
            session, incident_id=incident.id, metric_point=True
        ),
        0,
    )
    for point, reason in metric_candidates:
        if metric_remaining <= 0:
            break
        if repository.add_metric_evidence(
            session,
            incident_id=incident.id,
            metric_point_id=point.id,
            relevance_reason=reason,
        ):
            metric_remaining -= 1
            added = True

    error_type = settings.detection_connection_timeout_error_type
    logs = repository.error_logs(
        session,
        service_id=service.id,
        start=window_start,
        end=window_end,
        error_type=error_type,
    )
    logs.sort(key=lambda event: _sort_key(event.occurred_at, peak_at, event.id))
    log_remaining = max(
        settings.detection_evidence_log_limit
        - repository.evidence_count(
            session, incident_id=incident.id, telemetry_event=True
        ),
        0,
    )
    for event in logs:
        if log_remaining <= 0:
            break
        if repository.add_log_evidence(
            session,
            incident_id=incident.id,
            telemetry_event_id=event.id,
            relevance_reason=_log_reason(event, error_type),
        ):
            log_remaining -= 1
            added = True

    if rule_id == RULE_SMOKE_CHECK:
        if correlate_smoke_deployment:
            # Freeze the deployment that exists when the incident is created.
            earliest = incident.started_at - timedelta(
                seconds=settings.detection_deploy_regression_window_seconds
            )
            deployments = repository.deployments_before(
                session,
                service_id=service.id,
                environment=service.environment,
                started_at=incident.started_at,
                earliest=earliest,
                limit=1,
            )
            for deployment in deployments:
                if repository.add_deployment_evidence(
                    session,
                    incident_id=incident.id,
                    deployment_event_id=deployment.id,
                    relevance_reason=_smoke_deployment_reason(incident, deployment),
                ):
                    added = True
        return added

    earliest = incident.started_at - timedelta(
        seconds=settings.detection_deployment_window_seconds
    )
    deployments = repository.deployments_before(
        session,
        service_id=service.id,
        environment=service.environment,
        started_at=incident.started_at,
        earliest=earliest,
        limit=settings.detection_evidence_deployment_limit,
    )
    deployment_remaining = max(
        settings.detection_evidence_deployment_limit
        - repository.evidence_count(
            session, incident_id=incident.id, deployment_event=True
        ),
        0,
    )
    for deployment in deployments:
        if deployment_remaining <= 0:
            break
        if repository.add_deployment_evidence(
            session,
            incident_id=incident.id,
            deployment_event_id=deployment.id,
            relevance_reason=_deployment_reason(incident, deployment),
        ):
            deployment_remaining -= 1
            added = True

    return added
