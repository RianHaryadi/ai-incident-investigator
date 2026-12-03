"""Deterministic incident detection (T3).

Rules are evaluated from raw telemetry only; no LLM or external network call is
made here. Thresholds and sample sizes come from :mod:`app.core.config`.

Semantics (see docs/metric-taxonomy.md):

* ``http_requests_total`` — every point is one increment (``value == 1``) and
  carries ``status_class`` in its labels. Requests in a window are
  ``SUM(value)``; 5xx errors are ``SUM(value) WHERE status_class = '5xx'``.
* ``http_request_duration_ms`` — one sample per request; p95 uses nearest-rank
  over the raw samples.
* ``db_pool_used`` / ``db_pool_max`` — gauges; the ratio is
  ``max(used) / max(max)`` within the window.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Sequence
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.logging import get_logger
from app.models import Incident, MetricPoint, Service
from app.repositories import detection as repository
from app.schemas.detection import (
    DetectionResultItem,
    DetectionRunRequest,
    DetectionRunResponse,
)
from app.schemas.enums import IncidentStatus, Severity
from app.services import correlation
from app.smoke.registry import (
    ServiceTier,
    SmokeRegistry,
    load_registry,
    tier_failure_threshold,
    tier_interval_seconds,
)

logger = get_logger(__name__)

RULE_ERROR_RATE = "error_rate_spike"
RULE_DB_POOL = "db_pool_exhaustion"
RULE_LATENCY = "latency_spike"
RULE_DEPLOY_REGRESSION = "deploy_regression"
RULE_SMOKE_CHECK = "smoke_check_failed"
# The unit the smoke runner emits for its boolean observations.
SMOKE_UNIT = "boolean"

RULE_TITLES = {
    RULE_ERROR_RATE: "Elevated API error rate",
    RULE_DB_POOL: "Database connection pool exhaustion",
    RULE_LATENCY: "Elevated API latency",
    RULE_DEPLOY_REGRESSION: "Error spike after deployment",
    RULE_SMOKE_CHECK: "Smoke check failed",
}

_SEVERITY_ORDER = {
    Severity.DEBUG: 0,
    Severity.INFO: 1,
    Severity.WARNING: 2,
    Severity.ERROR: 3,
    Severity.CRITICAL: 4,
}


@dataclass(frozen=True)
class RuleEvaluation:
    rule_id: str
    triggered: bool
    sufficient_sample: bool
    reason: str
    severity: Severity
    started_at: datetime | None
    peak_at: datetime | None
    latest_at: datetime | None
    # The exact metric rows that are evidence for this evaluation. Only the
    # smoke rule uses it; every other rule leaves it empty and its evidence
    # selection stays exactly as it was.
    evidence_metric_ids: tuple[UUID, ...] = ()


def percentile_nearest_rank(values: Sequence[float], percentile: float) -> float:
    """Nearest-rank percentile over raw samples (no interpolation).

    For 20 samples and ``percentile=0.95`` the rank is ``ceil(19) = 19`` and the
    returned value is ``sorted[18]``.
    """

    if not values:
        raise ValueError("percentile needs at least one sample")
    if not 0 < percentile <= 1:
        raise ValueError("percentile must be in (0, 1]")
    ordered = sorted(values)
    rank = math.ceil(percentile * len(ordered))
    return ordered[rank - 1]


def incident_fingerprint(
    service_id: UUID, environment: str, rule_id: str
) -> str:
    """Stable sha256 hex of ``(service_id, environment, rule_id)``."""

    payload = f"{service_id}:{environment}:{rule_id}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _format_count(value: float) -> str:
    return f"{value:.0f}" if float(value).is_integer() else f"{value:g}"


def _max_severity(left: Severity, right: Severity) -> Severity:
    return left if _SEVERITY_ORDER[left] >= _SEVERITY_ORDER[right] else right


def _max_time(values: Sequence[datetime]) -> datetime | None:
    return max(values) if values else None


def _resolve_window(
    payload: DetectionRunRequest, settings: Settings
) -> tuple[datetime, datetime, int]:
    requested = payload.window_seconds or settings.detection_window_seconds
    now = datetime.now(timezone.utc)

    if payload.from_ is not None and payload.to is not None:
        start, end = payload.from_, payload.to
    elif payload.from_ is not None:
        start = payload.from_
        end = start + timedelta(seconds=requested)
    elif payload.to is not None:
        end = payload.to
        start = end - timedelta(seconds=requested)
    else:
        end = now
        start = end - timedelta(seconds=requested)

    if start >= end:
        raise ApiError(
            "DETECTION_INVALID_WINDOW",
            "'from' must be earlier than 'to'",
            status_code=422,
        )

    window_seconds = int((end - start).total_seconds())
    if window_seconds > settings.detection_max_window_seconds:
        raise ApiError(
            "DETECTION_WINDOW_TOO_LARGE",
            f"Window is {window_seconds}s; the maximum is "
            f"{settings.detection_max_window_seconds}s",
            status_code=422,
        )
    return start, end, window_seconds


def _evaluate_error_rate(
    session: Session,
    *,
    service: Service,
    start: datetime,
    end: datetime,
    window_seconds: int,
    settings: Settings,
) -> RuleEvaluation:
    points = repository.metric_points(
        session,
        service_id=service.id,
        metric_names=("http_requests_total",),
        start=start,
        end=end,
    )
    total_requests = sum(point.value for point in points)
    error_points = [
        point
        for point in points
        if str(point.labels.get("status_class", "")).lower() == "5xx"
    ]
    error_requests = sum(point.value for point in error_points)
    latest = _max_time([point.recorded_at for point in points])

    threshold = settings.detection_error_rate_threshold
    minimum = settings.detection_error_rate_min_requests

    if total_requests < minimum:
        return RuleEvaluation(
            rule_id=RULE_ERROR_RATE,
            triggered=False,
            sufficient_sample=False,
            reason=(
                f"insufficient sample: {_format_count(total_requests)} requests"
                f" in {window_seconds}s window (minimum {minimum})"
            ),
            severity=settings.detection_error_rate_severity,
            started_at=None,
            peak_at=latest,
            latest_at=latest,
        )

    ratio = error_requests / total_requests
    triggered = ratio > threshold
    if triggered:
        reason = (
            f"error ratio {ratio:.4f} ({_format_count(error_requests)}/"
            f"{_format_count(total_requests)} requests are 5xx) > "
            f"threshold {threshold:.2f} in {window_seconds}s window"
        )
    else:
        reason = (
            f"error ratio {ratio:.4f} ({_format_count(error_requests)}/"
            f"{_format_count(total_requests)} requests are 5xx) <= "
            f"threshold {threshold:.2f} in {window_seconds}s window"
        )

    started = (
        min(point.recorded_at for point in error_points) if error_points else None
    )
    peak = (
        max(point.recorded_at for point in error_points) if error_points else latest
    )
    return RuleEvaluation(
        rule_id=RULE_ERROR_RATE,
        triggered=triggered,
        sufficient_sample=True,
        reason=reason,
        severity=settings.detection_error_rate_severity,
        started_at=started,
        peak_at=peak,
        latest_at=latest,
    )


def _evaluate_db_pool(
    session: Session,
    *,
    service: Service,
    start: datetime,
    end: datetime,
    window_seconds: int,
    settings: Settings,
) -> RuleEvaluation:
    points = repository.metric_points(
        session,
        service_id=service.id,
        metric_names=("db_pool_used", "db_pool_max"),
        start=start,
        end=end,
    )
    used_points = [point for point in points if point.metric_name == "db_pool_used"]
    max_points = [point for point in points if point.metric_name == "db_pool_max"]
    timeout_error_type = settings.detection_connection_timeout_error_type
    timeouts = repository.timeout_logs(
        session,
        service_id=service.id,
        start=start,
        end=end,
        error_type=timeout_error_type,
    )

    capacity = max((point.value for point in max_points), default=0.0)
    pool_samples = len(used_points)
    ratio = (
        max((point.value for point in used_points), default=0.0) / capacity
        if capacity > 0
        else 0.0
    )
    pool_sufficient = (
        pool_samples >= settings.detection_db_pool_min_samples and capacity > 0
    )
    timeout_sufficient = len(timeouts) >= settings.detection_db_timeout_log_min
    pool_triggered = (
        pool_sufficient and ratio > settings.detection_db_pool_ratio_threshold
    )
    triggered = pool_triggered or timeout_sufficient

    latest = _max_time(
        [point.recorded_at for point in used_points]
        + [event.occurred_at for event in timeouts]
    )

    if not pool_sufficient and not timeout_sufficient:
        details = (
            f"{pool_samples} db_pool_used samples (minimum "
            f"{settings.detection_db_pool_min_samples})"
        )
        if capacity <= 0:
            details += ", no positive db_pool_max"
        return RuleEvaluation(
            rule_id=RULE_DB_POOL,
            triggered=False,
            sufficient_sample=False,
            reason=(
                f"insufficient sample: {details} and {len(timeouts)} "
                f"{timeout_error_type} logs (minimum "
                f"{settings.detection_db_timeout_log_min}) in {window_seconds}s"
                " window"
            ),
            severity=settings.detection_db_pool_severity,
            started_at=None,
            peak_at=latest,
            latest_at=latest,
        )

    reasons: list[str] = []
    if pool_triggered:
        reasons.append(
            f"pool ratio {ratio:.2f} (max used "
            f"{_format_count(max(point.value for point in used_points))}/"
            f"{_format_count(capacity)}) > threshold "
            f"{settings.detection_db_pool_ratio_threshold:.2f} with "
            f"{pool_samples} samples"
        )
    elif pool_sufficient:
        reasons.append(
            f"pool ratio {ratio:.2f} <= threshold "
            f"{settings.detection_db_pool_ratio_threshold:.2f}"
        )
    else:
        reasons.append(
            f"{pool_samples} db_pool_used samples < minimum "
            f"{settings.detection_db_pool_min_samples}"
        )

    if timeout_sufficient:
        reasons.append(
            f"{len(timeouts)} {timeout_error_type} logs >= minimum "
            f"{settings.detection_db_timeout_log_min}"
        )
    else:
        reasons.append(
            f"{len(timeouts)} {timeout_error_type} logs < minimum "
            f"{settings.detection_db_timeout_log_min}"
        )

    started_candidates: list[datetime] = []
    if pool_triggered:
        threshold = settings.detection_db_pool_ratio_threshold
        anomalous = [
            point.recorded_at
            for point in used_points
            if point.value / capacity > threshold
        ]
        if anomalous:
            started_candidates.append(min(anomalous))
    if timeout_sufficient:
        started_candidates.append(min(event.occurred_at for event in timeouts))

    return RuleEvaluation(
        rule_id=RULE_DB_POOL,
        triggered=triggered,
        sufficient_sample=True,
        reason=f"{'; '.join(reasons)} in {window_seconds}s window",
        severity=settings.detection_db_pool_severity,
        started_at=min(started_candidates) if started_candidates else None,
        peak_at=latest,
        latest_at=latest,
    )


def _evaluate_latency(
    session: Session,
    *,
    service: Service,
    start: datetime,
    end: datetime,
    window_seconds: int,
    settings: Settings,
) -> RuleEvaluation:
    points = repository.metric_points(
        session,
        service_id=service.id,
        metric_names=("http_request_duration_ms",),
        start=start,
        end=end,
    )
    samples = [point.value for point in points]
    minimum = settings.detection_latency_min_samples
    threshold = settings.detection_latency_p95_threshold_ms
    latest = _max_time([point.recorded_at for point in points])

    if len(samples) < minimum:
        return RuleEvaluation(
            rule_id=RULE_LATENCY,
            triggered=False,
            sufficient_sample=False,
            reason=(
                f"insufficient sample: {len(samples)} latency samples"
                f" in {window_seconds}s window (minimum {minimum})"
            ),
            severity=settings.detection_latency_severity,
            started_at=None,
            peak_at=latest,
            latest_at=latest,
        )

    p95 = percentile_nearest_rank(samples, 0.95)
    triggered = p95 > threshold
    if triggered:
        reason = (
            f"latency p95 {p95:.0f}ms > threshold {threshold:.0f}ms"
            f" over {len(samples)} samples in {window_seconds}s window"
        )
    else:
        reason = (
            f"latency p95 {p95:.0f}ms <= threshold {threshold:.0f}ms"
            f" over {len(samples)} samples in {window_seconds}s window"
        )
    slowest = max(points, key=lambda point: point.value)
    return RuleEvaluation(
        rule_id=RULE_LATENCY,
        triggered=triggered,
        sufficient_sample=True,
        reason=reason,
        severity=settings.detection_latency_severity,
        started_at=slowest.recorded_at if triggered else None,
        peak_at=slowest.recorded_at,
        latest_at=latest,
    )


def _evaluate_deploy_regression(
    session: Session,
    *,
    service: Service,
    start: datetime,
    end: datetime,
    window_seconds: int,
    settings: Settings,
) -> RuleEvaluation:
    lookback = settings.detection_deploy_regression_window_seconds
    if lookback <= 0:
        return RuleEvaluation(
            rule_id=RULE_DEPLOY_REGRESSION,
            triggered=False,
            sufficient_sample=False,
            reason="deploy regression check disabled (window 0s)",
            severity=settings.detection_deploy_regression_severity,
            started_at=None,
            peak_at=None,
            latest_at=None,
        )
    earliest_deploy = end - timedelta(seconds=lookback)
    deployments = repository.deployments_before(
        session,
        service_id=service.id,
        environment=service.environment,
        started_at=end,
        earliest=earliest_deploy,
        limit=1,
    )
    if not deployments:
        return RuleEvaluation(
            rule_id=RULE_DEPLOY_REGRESSION,
            triggered=False,
            sufficient_sample=False,
            reason=(
                f"insufficient sample: no deployment in last {lookback}s"
                f" (service {service.name}/{service.environment})"
            ),
            severity=settings.detection_deploy_regression_severity,
            started_at=None,
            peak_at=None,
            latest_at=None,
        )
    deployment = deployments[0]
    points = repository.metric_points(
        session,
        service_id=service.id,
        metric_names=("http_requests_total",),
        start=max(start, deployment.deployed_at),
        end=end,
    )
    total_requests = sum(point.value for point in points)
    error_requests = sum(
        point.value
        for point in points
        if str(point.labels.get("status_class", "")).lower() == "5xx"
    )
    latest = _max_time([point.recorded_at for point in points])
    minimum = settings.detection_error_rate_min_requests
    threshold = settings.detection_deploy_regression_error_rate_threshold

    if total_requests < minimum:
        return RuleEvaluation(
            rule_id=RULE_DEPLOY_REGRESSION,
            triggered=False,
            sufficient_sample=False,
            reason=(
                f"insufficient sample: {_format_count(total_requests)} requests"
                f" since deploy {deployment.version} (minimum {minimum})"
            ),
            severity=settings.detection_deploy_regression_severity,
            started_at=None,
            peak_at=latest,
            latest_at=latest,
        )
    ratio = error_requests / total_requests
    triggered = ratio > threshold
    if triggered:
        reason = (
            f"error ratio {ratio:.4f} ({_format_count(error_requests)}/"
            f"{_format_count(total_requests)} requests are 5xx) > threshold"
            f" {threshold:.2f} since deploy {deployment.version}"
        )
    else:
        reason = (
            f"error ratio {ratio:.4f} since deploy {deployment.version} <="
            f" threshold {threshold:.2f}"
        )
    return RuleEvaluation(
        rule_id=RULE_DEPLOY_REGRESSION,
        triggered=triggered,
        sufficient_sample=True,
        reason=reason,
        severity=settings.detection_deploy_regression_severity,
        started_at=deployment.deployed_at if triggered else None,
        peak_at=latest,
        latest_at=latest,
    )


def _smoke_registry(settings: Settings) -> SmokeRegistry | None:
    """Load the smoke registry, or ``None`` when it cannot be used.

    A missing or malformed registry must never break detection: the other
    rules keep running and the smoke rule reports "insufficient sample".
    """

    try:
        return load_registry(settings.smoke_registry_path)
    except Exception as exc:  # noqa: BLE001 - a broken registry is not fatal
        logger.warning(
            "Smoke registry unavailable (%s); smoke rule is skipped",
            type(exc).__name__,
        )
        return None


def _is_valid_smoke_observation(
    point: MetricPoint, declared: set[str]
) -> bool:
    """Is this observation a well-formed report of a declared smoke check?

    The metric ingest endpoint is open to every producer holding the ingest
    key, so an observation only counts when it carries the boolean unit, a
    strictly 0/1 value, and the name of a check the registry declares for this
    service. Anything else is ignored rather than trusted.
    """

    if point.unit != SMOKE_UNIT:
        return False
    if point.value not in (0, 1):
        return False
    check_name = point.labels.get("check")
    if not isinstance(check_name, str) or not check_name:
        return False
    return check_name in declared


def _evaluate_smoke_check(
    session: Session,
    *,
    service: Service,
    start: datetime,
    end: datetime,
    window_seconds: int,
    settings: Settings,
    registry: SmokeRegistry | None,
) -> RuleEvaluation:
    """Raise an incident when a smoke check failed N times in a row.

    ``N`` is the failure threshold of the service tier, taken from the smoke
    registry. The lookback is ``tier interval * N``, not the request window:
    the standard tier probes every 300s and needs three consecutive failures,
    a 900s span that a 300s window can never contain.
    """

    severity = settings.detection_smoke_critical_severity
    if registry is None:
        return RuleEvaluation(
            rule_id=RULE_SMOKE_CHECK,
            triggered=False,
            sufficient_sample=False,
            reason="smoke registry unavailable; smoke check not evaluated",
            severity=severity,
            started_at=None,
            peak_at=None,
            latest_at=None,
        )

    entry = registry.find(service.name, service.environment)
    if entry is None:
        return RuleEvaluation(
            rule_id=RULE_SMOKE_CHECK,
            triggered=False,
            sufficient_sample=False,
            reason=(
                f"insufficient sample: service {service.name}/"
                f"{service.environment} is not in the smoke registry"
            ),
            severity=severity,
            started_at=None,
            peak_at=None,
            latest_at=None,
        )

    tier = entry.tier
    threshold = tier_failure_threshold(tier, settings)
    interval = tier_interval_seconds(tier, settings)
    if tier is ServiceTier.STANDARD:
        severity = settings.detection_smoke_standard_severity

    # The registry is the trust boundary: only the checks it declares for this
    # service can be probed, so only those may raise an incident.
    declared = {check.name for check in entry.checks}

    lookback = interval * threshold
    # The streak is bound to the tier cadence, not to the request window: an
    # operator-supplied wide window must not keep an old streak alive.
    earliest = end - timedelta(seconds=lookback)
    points = repository.metric_points(
        session,
        service_id=service.id,
        metric_names=("smoke_check_failed",),
        start=earliest,
        end=end,
    )
    valid = [
        point
        for point in points
        if _is_valid_smoke_observation(point, declared)
    ]
    if not valid:
        return RuleEvaluation(
            rule_id=RULE_SMOKE_CHECK,
            triggered=False,
            sufficient_sample=False,
            reason=(
                f"insufficient sample: no valid smoke_check_failed observations "
                f"for {service.name}/{service.environment} in the last "
                f"{lookback}s"
            ),
            severity=severity,
            started_at=None,
            peak_at=None,
            latest_at=None,
        )

    grouped: dict[str, list[MetricPoint]] = {}
    for point in valid:
        check_name = str(point.labels["check"])
        grouped.setdefault(check_name, []).append(point)

    failing: list[tuple[str, list[MetricPoint]]] = []
    for check_name in sorted(grouped):
        ordered = grouped[check_name]
        tail = ordered[-threshold:]
        if len(tail) == threshold and all(point.value == 1 for point in tail):
            failing.append((check_name, tail))

    latest = max(point.recorded_at for point in valid)

    if not failing:
        # A clear verdict requires every declared check to have spoken for
        # itself: the latest valid observation of each must be a pass. A
        # sibling's healthy data must never clear a check that went silent.
        all_clear = all(
            grouped.get(name)
            and grouped[name][-1].value == 0
            for name in sorted(declared)
        )
        if not all_clear:
            return RuleEvaluation(
                rule_id=RULE_SMOKE_CHECK,
                triggered=False,
                sufficient_sample=False,
                reason=(
                    f"insufficient sample: not every declared smoke check of "
                    f"{service.name}/{service.environment} reported a pass "
                    f"(tier {tier.value}, threshold {threshold})"
                ),
                severity=severity,
                started_at=None,
                peak_at=latest,
                latest_at=latest,
            )
        return RuleEvaluation(
            rule_id=RULE_SMOKE_CHECK,
            triggered=False,
            sufficient_sample=True,
            reason=(
                f"no smoke check failed {threshold} consecutive times "
                f"(tier {tier.value}, threshold {threshold})"
            ),
            severity=severity,
            started_at=None,
            peak_at=latest,
            latest_at=latest,
        )

    names = ", ".join(name for name, _ in failing)
    started = min(tail[0].recorded_at for _, tail in failing)
    peak = max(tail[-1].recorded_at for _, tail in failing)
    evidence_ids = tuple(
        point.id for _, tail in failing for point in tail
    )
    return RuleEvaluation(
        rule_id=RULE_SMOKE_CHECK,
        triggered=True,
        sufficient_sample=True,
        reason=(
            f"smoke check failed {threshold} consecutive times "
            f"(tier {tier.value}, threshold {threshold}): {names}"
        ),
        severity=severity,
        started_at=started,
        peak_at=peak,
        latest_at=latest,
        evidence_metric_ids=evidence_ids,
    )


def _maybe_auto_resolve(
    session: Session,
    *,
    service: Service,
    evaluation: RuleEvaluation,
    settings: Settings,
    pending_alerts: list[dict],
) -> UUID | None:
    """Resolve an active incident after N consecutive clear runs.

    Returns the resolved incident id, else None.
    """
    threshold = settings.detection_auto_resolve_clears
    if threshold <= 0:
        return None
    fingerprint = incident_fingerprint(
        service.id, service.environment, evaluation.rule_id
    )
    incident = repository.active_incident_for_update(session, fingerprint)
    if incident is None:
        return None
    incident.consecutive_clear_count = (incident.consecutive_clear_count or 0) + 1
    if incident.consecutive_clear_count < threshold:
        return None
    now = datetime.now(timezone.utc)
    incident.status = IncidentStatus.RESOLVED
    incident.resolved_at = now
    incident.resolved_by = "auto-resolve"
    incident.resolution_note = (
        f"auto-resolved after {threshold} consecutive clear "
        f"detection runs ({evaluation.rule_id})"
    )
    incident.consecutive_clear_count = 0
    resolved_id = incident.id
    pending_alerts.append(
        {
            "event": "resolved",
            "title": incident.title,
            "severity": incident.severity.value,
            "service": service.name,
            "environment": service.environment,
            "incident_id": incident.id,
            "reason": incident.resolution_note or "auto-resolved",
        }
    )
    return resolved_id


def _persist_incident(
    session: Session,
    *,
    service: Service,
    evaluation: RuleEvaluation,
    window_start: datetime,
    window_end: datetime,
    settings: Settings,
) -> tuple[Incident, str]:
    fingerprint = incident_fingerprint(
        service.id, service.environment, evaluation.rule_id
    )
    incident = repository.active_incident_for_update(session, fingerprint)
    created = False
    updated = False

    if incident is None:
        started_at = evaluation.started_at or window_start
        incident = Incident(
            service_id=service.id,
            title=RULE_TITLES[evaluation.rule_id],
            severity=evaluation.severity,
            status=IncidentStatus.OPEN,
            started_at=started_at,
            rule_id=evaluation.rule_id,
            occurrence_count=1,
            last_detected_at=evaluation.latest_at or started_at,
            fingerprint=fingerprint,
        )
        try:
            with session.begin_nested():
                session.add(incident)
                session.flush()
            created = True
        except IntegrityError:
            # A concurrent detection run created the active incident first.
            session.expunge(incident)
            incident = repository.active_incident_for_update(session, fingerprint)
            if incident is None:
                raise

    if not created:
        if incident.consecutive_clear_count:
            incident.consecutive_clear_count = 0
            updated = True
        merged_severity = _max_severity(incident.severity, evaluation.severity)
        if merged_severity != incident.severity:
            incident.severity = merged_severity
            updated = True
        if (
            evaluation.latest_at is not None
            and evaluation.latest_at > incident.last_detected_at
        ):
            incident.last_detected_at = evaluation.latest_at
            incident.occurrence_count += 1
            updated = True

    evidence_added = correlation.correlate_evidence(
        session,
        service=service,
        incident=incident,
        rule_id=evaluation.rule_id,
        window_start=window_start,
        window_end=window_end,
        peak_at=evaluation.peak_at or incident.started_at,
        settings=settings,
        metric_point_ids=evaluation.evidence_metric_ids,
        correlate_smoke_deployment=created,
    )

    if created:
        action = "created"
    elif updated or evidence_added:
        action = "updated"
    else:
        action = "unchanged"
    return incident, action


def run_detection(
    session: Session, payload: DetectionRunRequest | None = None
) -> DetectionRunResponse:
    """Evaluate all rules for every matching service and upsert incidents."""

    settings = get_settings()
    request = payload or DetectionRunRequest()
    window_start, window_end, window_seconds = _resolve_window(request, settings)
    # The registry is loaded once per run: it is a file on disk and the tier
    # policy must not be re-read for every service.
    smoke_registry = _smoke_registry(settings)

    services = repository.list_services(
        session,
        service_name=request.service_name,
        environment=request.environment,
    )

    results: list[DetectionResultItem] = []
    created_count = 0
    updated_count = 0
    pending_alerts: list[dict] = []

    for service in services:
        evaluations = (
            _evaluate_error_rate(
                session,
                service=service,
                start=window_start,
                end=window_end,
                window_seconds=window_seconds,
                settings=settings,
            ),
            _evaluate_db_pool(
                session,
                service=service,
                start=window_start,
                end=window_end,
                window_seconds=window_seconds,
                settings=settings,
            ),
            _evaluate_latency(
                session,
                service=service,
                start=window_start,
                end=window_end,
                window_seconds=window_seconds,
                settings=settings,
            ),
            _evaluate_deploy_regression(
                session,
                service=service,
                start=window_start,
                end=window_end,
                window_seconds=window_seconds,
                settings=settings,
            ),
            _evaluate_smoke_check(
                session,
                service=service,
                start=window_start,
                end=window_end,
                window_seconds=window_seconds,
                settings=settings,
                registry=smoke_registry,
            ),
        )
        for evaluation in evaluations:
            action: str
            incident_id = None
            if not evaluation.triggered:
                action = (
                    "insufficient_sample"
                    if not evaluation.sufficient_sample
                    else "not_triggered"
                )
                if evaluation.sufficient_sample:
                    resolved_id = _maybe_auto_resolve(
                        session,
                        service=service,
                        evaluation=evaluation,
                        settings=settings,
                        pending_alerts=pending_alerts,
                    )
                    if resolved_id is not None:
                        action = "auto_resolved"
                        incident_id = resolved_id
            else:
                incident, action = _persist_incident(
                    session,
                    service=service,
                    evaluation=evaluation,
                    window_start=window_start,
                    window_end=window_end,
                    settings=settings,
                )
                incident_id = incident.id
                if action == "created":
                    created_count += 1
                    pending_alerts.append(
                        {
                            "event": "created",
                            "title": RULE_TITLES.get(
                                evaluation.rule_id, evaluation.rule_id
                            ),
                            "severity": evaluation.severity.value,
                            "service": service.name,
                            "environment": service.environment,
                            "incident_id": incident.id,
                            "reason": evaluation.reason,
                        }
                    )
                elif action == "updated":
                    updated_count += 1

            results.append(
                DetectionResultItem(
                    service=service.name,
                    environment=service.environment,
                    rule=evaluation.rule_id,
                    triggered=evaluation.triggered,
                    reason=evaluation.reason,
                    incident_id=incident_id,
                    action=action,
                )
            )

    try:
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        logger.exception("Failed to persist detection results")
        raise ApiError(
            "DATABASE_ERROR", "Could not persist detection results", status_code=503
        ) from None

    for alert in pending_alerts:
        try:
            from app.services import alerting as alerting_service

            event = alert.pop("event", "created")
            if event == "resolved":
                alerting_service.notify_incident_resolved(
                    settings,
                    title=alert["title"],
                    severity=alert["severity"],
                    service=alert["service"],
                    environment=alert["environment"],
                    incident_id=alert["incident_id"],
                    resolved_by="auto-resolve",
                )
            else:
                alerting_service.notify_incident_created(settings, **alert)
        except Exception:
            logger.warning("Incident alert hook failed", exc_info=True)

    for item in results:
        if item.incident_id is None or item.action != "updated":
            continue
        try:
            from app.services import alerting as alerting_service

            alerting_service.send_ticket(
                settings,
                item.incident_id,
                event="update",
            )
        except Exception:
            logger.warning("Incident ticket hook failed", exc_info=True)

    return DetectionRunResponse(
        evaluated_services=len(services),
        evaluated_rules=len(RULE_TITLES),
        incidents_created=created_count,
        incidents_updated=updated_count,
        results=results,
    )
