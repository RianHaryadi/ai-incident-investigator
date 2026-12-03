"""Smoke-check detection rule: `smoke_check_failed` (SMOKE-4).

The rule reads the `smoke_check_failed` metric the smoke runner ingests: a
value of 1 means the check failed, a value of 0 means it passed. It raises one
incident per service when a check failed N consecutive times, where N comes
from the service tier in the smoke registry.

The registry is the trust boundary: only checks the registry declares for the
service may participate, and only well-formed boolean observations count.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import yaml
from sqlalchemy import func, select

from app.core.config import Settings
from app.models import DeploymentEvent, Incident, IncidentEvidence, MetricPoint, Service
from app.schemas.detection import DetectionRunRequest
from app.schemas.enums import Severity
from app.services import detection

BASE = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)
WINDOW = 300

SMOKE_METRIC = "smoke_check_failed"


def make_service(db, name: str = "demo-svc", environment: str = "demo") -> Service:
    service = Service(name=name, environment=environment)
    db.add(service)
    db.flush()
    return service


def write_registry(tmp_path, services: list[dict]) -> str:
    """Write a registry file and return its path."""

    path = tmp_path / "services.yaml"
    path.write_text(yaml.safe_dump({"services": services}), encoding="utf-8")
    return str(path)


def registry_entry(
    *,
    name: str = "demo-svc",
    environment: str = "demo",
    tier: str = "critical",
    checks: list[str] | None = None,
) -> dict:
    return {
        "name": name,
        "environment": environment,
        "type": "api",
        "tier": tier,
        "owner": "someone",
        "base_url": "https://demo.example",
        "checks": [
            {
                "name": check,
                "path": f"/{check}",
                "expect_json": {"status": "ok"},
            }
            for check in (checks or ["api-health"])
        ],
    }


def use_settings(monkeypatch, tmp_path, **overrides) -> Settings:
    """Point detection at a throwaway registry and return the settings."""

    values = {
        "_env_file": None,
        "app_env": "local",
        "smoke_registry_path": write_registry(
            tmp_path, overrides.pop("registry", [registry_entry()])
        ),
    }
    values.update(overrides)
    settings = Settings(**values)
    monkeypatch.setattr(detection, "get_settings", lambda: settings)
    return settings


def add_smoke_points(
    db,
    service: Service,
    *,
    check: str | None = "api-health",
    values: list[float],
    start: datetime = BASE,
    step_seconds: int = 60,
    reason: str = "timeout",
    unit: str = "boolean",
) -> list[MetricPoint]:
    cursor = start
    points = []
    for value in values:
        labels: dict = {
            "status_code": "500" if value else "200",
            "duration_ms": "12",
            "reason": reason,
        }
        if check is not None:
            labels["check"] = check
        points.append(
            MetricPoint(
                service_id=service.id,
                metric_name=SMOKE_METRIC,
                value=float(value),
                unit=unit,
                recorded_at=cursor,
                labels=labels,
            )
        )
        cursor += timedelta(seconds=step_seconds)
    db.add_all(points)
    db.flush()
    return points


def run(db, *, start: datetime = BASE, end: datetime | None = None, **overrides):
    payload = DetectionRunRequest.model_validate(
        {"from": start, "to": end or (start + timedelta(seconds=WINDOW)), **overrides}
    )
    return detection.run_detection(db, payload)


def result_for(response, rule: str):
    matches = [item for item in response.results if item.rule == rule]
    assert len(matches) == 1, matches
    return matches[0]


def incidents(db) -> list[Incident]:
    db.expire_all()
    return list(db.scalars(select(Incident).order_by(Incident.fingerprint)).all())


def evidence_for_check(db, incident_id, check: str) -> list[IncidentEvidence]:
    rows = db.execute(
        select(IncidentEvidence, MetricPoint)
        .join(MetricPoint, IncidentEvidence.metric_point_id == MetricPoint.id)
        .where(IncidentEvidence.incident_id == incident_id)
    ).all()
    return [
        evidence
        for evidence, point in rows
        if point.labels.get("check") == check
    ]


# --- The rule ---------------------------------------------------------------

def test_consecutive_failures_create_one_incident(db, tmp_path, monkeypatch) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1])  # critical threshold is 2

    response = run(db, end=BASE + timedelta(seconds=60))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is True
    assert item.action == "created"
    assert item.incident_id is not None

    rows = incidents(db)
    assert len(rows) == 1
    assert rows[0].rule_id == detection.RULE_SMOKE_CHECK
    assert rows[0].severity is Severity.ERROR

def test_internal_error_observations_create_one_incident_with_internal_error_evidence(
    db, tmp_path, monkeypatch
) -> None:
    """A broken prober counts as a failed check, not a missing one."""

    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1], reason="internal_error")

    response = run(db, end=BASE + timedelta(seconds=60))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is True
    assert item.action == "created"

    rows = incidents(db)
    assert len(rows) == 1
    incident = rows[0]
    assert incident.rule_id == detection.RULE_SMOKE_CHECK
    assert incident.severity is Severity.ERROR

    evidence = evidence_for_check(db, incident.id, "api-health")
    assert len(evidence) == 2
    assert all(
        "internal_error" in row.relevance_reason for row in evidence
    )
    # The rule set did not grow.
    assert response.evaluated_rules == 5


def test_a_pass_breaks_the_streak(db, tmp_path, monkeypatch) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1, 0])

    response = run(db, end=BASE + timedelta(seconds=120))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert incidents(db) == []


def test_a_pass_in_the_middle_does_not_trigger(db, tmp_path, monkeypatch) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 0, 1])

    response = run(db, end=BASE + timedelta(seconds=120))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert incidents(db) == []


def test_a_streak_ending_in_two_failures_triggers(db, tmp_path, monkeypatch) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[0, 1, 1])

    response = run(db, end=BASE + timedelta(seconds=120))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is True
    assert incidents(db) != []


def test_fewer_failures_than_the_threshold_create_no_incident(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[1])

    response = run(db, end=BASE + timedelta(seconds=1))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert incidents(db) == []


def test_two_failing_checks_create_one_incident_with_evidence_for_both(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(
        monkeypatch,
        tmp_path,
        registry=[registry_entry(checks=["api-health", "api-page"])],
    )
    service = make_service(db)
    add_smoke_points(db, service, check="api-health", values=[1, 1])
    add_smoke_points(db, service, check="api-page", values=[1, 1])

    response = run(db, end=BASE + timedelta(seconds=60))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is True
    assert "api-health" in item.reason
    assert "api-page" in item.reason

    rows = incidents(db)
    assert len(rows) == 1
    incident = rows[0]
    assert len(evidence_for_check(db, incident.id, "api-health")) == 2
    assert len(evidence_for_check(db, incident.id, "api-page")) == 2


def test_evidence_reason_names_the_check_and_the_failure_reason(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1], reason="bad_status")

    run(db, end=BASE + timedelta(seconds=60))

    incident = incidents(db)[0]
    rows = evidence_for_check(db, incident.id, "api-health")
    assert rows
    assert "api-health" in rows[0].relevance_reason
    assert "bad_status" in rows[0].relevance_reason


def test_the_latest_deployment_before_the_streak_is_attached(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    db.add(
        DeploymentEvent(
            service_id=service.id,
            version="near",
            environment="demo",
            deployed_at=BASE - timedelta(seconds=300),
            metadata_={},
        )
    )
    db.add(
        DeploymentEvent(
            service_id=service.id,
            version="far",
            environment="demo",
            deployed_at=BASE - timedelta(seconds=3600),
            metadata_={},
        )
    )
    db.flush()
    add_smoke_points(db, service, values=[1, 1], start=BASE + timedelta(seconds=60))

    run(db, end=BASE + timedelta(seconds=120))

    incident = incidents(db)[0]
    rows = db.execute(
        select(IncidentEvidence, DeploymentEvent)
        .join(DeploymentEvent, IncidentEvidence.deployment_event_id == DeploymentEvent.id)
        .where(IncidentEvidence.incident_id == incident.id)
    ).all()
    assert len(rows) == 1
    evidence, deployment = rows[0]
    assert deployment.version == "near"
    assert "before the failed check" in evidence.relevance_reason
    assert "not causal proof" in evidence.relevance_reason


def test_two_detection_runs_do_not_duplicate_the_incident_or_the_evidence(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1])

    run(db, end=BASE + timedelta(seconds=60))
    run(db, end=BASE + timedelta(seconds=60))

    rows = incidents(db)
    assert len(rows) == 1
    incident = rows[0]
    assert len(evidence_for_check(db, incident.id, "api-health")) == 2


def test_a_pass_after_the_incident_auto_resolves_it(db, tmp_path, monkeypatch) -> None:
    use_settings(
        monkeypatch,
        tmp_path,
        detection_auto_resolve_clears=2,
    )
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1])

    run(db, end=BASE + timedelta(seconds=60))
    assert len(incidents(db)) == 1
    assert incidents(db)[0].status.value == "open"

    # A fresh successful observation breaks the streak.
    add_smoke_points(
        db, service, values=[0], start=BASE + timedelta(seconds=120)
    )

    run(db, end=BASE + timedelta(seconds=120))
    assert incidents(db)[0].status.value == "open"

    run(db, end=BASE + timedelta(seconds=120))
    assert incidents(db)[0].status.value == "resolved"


def test_a_service_missing_from_the_registry_is_not_evaluated(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(
        monkeypatch,
        tmp_path,
        registry=[registry_entry(name="other-svc", environment="prod")],
    )
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1, 1])

    response = run(db, end=BASE + timedelta(seconds=120))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert item.action == "insufficient_sample"
    assert incidents(db) == []


def test_a_broken_registry_does_not_break_the_other_rules(
    db, tmp_path, monkeypatch
) -> None:
    settings = use_settings(monkeypatch, tmp_path)
    broken = tmp_path / "broken.yaml"
    broken.write_text("services: [not-a-service]", encoding="utf-8")
    settings.smoke_registry_path = str(broken)
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1])

    response = run(db, end=BASE + timedelta(seconds=60))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    # The other rules keep working.
    assert response.results
    assert result_for(response, detection.RULE_ERROR_RATE).triggered is False


def test_a_standard_tier_streak_spanning_more_than_the_window_triggers(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(
        monkeypatch,
        tmp_path,
        registry=[registry_entry(tier="standard")],
    )
    service = make_service(db)
    # Three failures 300s apart: the streak is 600s long, the window is 300s.
    add_smoke_points(
        db,
        service,
        values=[1, 1, 1],
        start=BASE - timedelta(seconds=600),
        step_seconds=300,
    )

    response = run(db, start=BASE - timedelta(seconds=600), end=BASE)

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is True
    assert len(incidents(db)) == 1


def test_severity_follows_the_service_tier(db, tmp_path, monkeypatch) -> None:
    use_settings(
        monkeypatch,
        tmp_path,
        registry=[
            registry_entry(name="crit-svc", environment="demo", tier="critical"),
            registry_entry(name="std-svc", environment="demo", tier="standard"),
        ],
    )
    critical = make_service(db, name="crit-svc")
    standard = make_service(db, name="std-svc")
    add_smoke_points(db, critical, values=[1, 1])
    add_smoke_points(db, standard, values=[1, 1, 1])

    run(db, end=BASE + timedelta(seconds=120))

    rows = incidents(db)
    assert len(rows) == 2
    by_service = {row.service_id: row.severity for row in rows}
    assert by_service[critical.id] is Severity.ERROR
    assert by_service[standard.id] is Severity.WARNING


def test_detection_does_not_use_an_http_client() -> None:
    """Detection reads the database, never the network."""

    assert not hasattr(detection, "httpx")
    assert not hasattr(detection, "requests")


@pytest.mark.parametrize("value", [0, 1])
def test_the_metric_carries_one_boolean_value_per_observation(
    db, tmp_path, monkeypatch, value
) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[value])

    run(db, end=BASE + timedelta(seconds=1))

    count = db.scalar(
        select(func.count())
        .select_from(MetricPoint)
        .where(MetricPoint.metric_name == SMOKE_METRIC)
    )
    assert count == 1


# --- Trust boundary: only declared, well-formed observations count ----------

def test_an_undeclared_check_label_cannot_create_an_incident(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, check="made-up", values=[1, 1])

    response = run(db, end=BASE + timedelta(seconds=60))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert item.action == "insufficient_sample"
    assert incidents(db) == []


def test_a_missing_check_label_cannot_create_an_incident(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, check=None, values=[1, 1])

    response = run(db, end=BASE + timedelta(seconds=60))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert item.action == "insufficient_sample"
    assert incidents(db) == []


def test_a_wrong_unit_cannot_create_an_incident(db, tmp_path, monkeypatch) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1], unit="count")

    response = run(db, end=BASE + timedelta(seconds=60))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert item.action == "insufficient_sample"
    assert incidents(db) == []


@pytest.mark.parametrize("value", [7, 0.5])
def test_a_non_boolean_value_cannot_create_an_incident(
    db, tmp_path, monkeypatch, value
) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[value, value])

    response = run(db, end=BASE + timedelta(seconds=60))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert item.action == "insufficient_sample"
    assert incidents(db) == []


def test_an_undeclared_check_never_appears_in_the_reason_or_the_evidence(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    add_smoke_points(db, service, values=[1, 1])
    add_smoke_points(
        db,
        service,
        check="made-up",
        values=[1, 1],
        start=BASE + timedelta(seconds=60),
    )

    response = run(db, end=BASE + timedelta(seconds=120))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is True
    assert "made-up" not in item.reason

    incident = incidents(db)[0]
    assert evidence_for_check(db, incident.id, "made-up") == []
    assert len(evidence_for_check(db, incident.id, "api-health")) == 2


def test_a_sibling_failure_without_a_streak_is_not_attached_as_evidence(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(
        monkeypatch,
        tmp_path,
        registry=[registry_entry(checks=["api-health", "api-page"])],
    )
    service = make_service(db)
    add_smoke_points(db, service, check="api-health", values=[1, 1])
    # A single failure of the sibling: no streak, so it is not a cause.
    add_smoke_points(
        db,
        service,
        check="api-page",
        values=[1],
        start=BASE + timedelta(seconds=120),
    )

    response = run(db, end=BASE + timedelta(seconds=120))

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is True
    assert "api-page" not in item.reason

    incident = incidents(db)[0]
    assert evidence_for_check(db, incident.id, "api-page") == []
    assert len(evidence_for_check(db, incident.id, "api-health")) == 2


# --- Safe clear semantics ---------------------------------------------------

def test_a_sibling_pass_cannot_clear_a_silent_failing_check(
    db, tmp_path, monkeypatch
) -> None:
    """The failing check must report its own pass before the incident clears."""

    use_settings(
        monkeypatch,
        tmp_path,
        registry=[registry_entry(checks=["api-health", "api-page"])],
        detection_auto_resolve_clears=1,
    )
    service = make_service(db)
    add_smoke_points(db, service, check="api-health", values=[1, 1])

    run(db, end=BASE + timedelta(seconds=60))
    assert len(incidents(db)) == 1
    assert incidents(db)[0].status.value == "open"

    # api-health stops reporting; the sibling reports healthy passes.
    add_smoke_points(
        db,
        service,
        check="api-page",
        values=[0, 0, 0],
        start=BASE + timedelta(seconds=600),
        step_seconds=60,
    )

    response = run(db, end=BASE + timedelta(seconds=720))
    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    # The silent check keeps the verdict undecided: no clear run is counted.
    assert item.action == "insufficient_sample"
    assert incidents(db)[0].status.value == "open"

    run(db, end=BASE + timedelta(seconds=720))
    assert incidents(db)[0].status.value == "open"


def test_the_failing_check_clears_the_incident_with_its_own_pass(
    db, tmp_path, monkeypatch
) -> None:
    use_settings(
        monkeypatch,
        tmp_path,
        registry=[registry_entry(checks=["api-health", "api-page"])],
        detection_auto_resolve_clears=1,
    )
    service = make_service(db)
    add_smoke_points(db, service, check="api-health", values=[1, 1])
    add_smoke_points(
        db,
        service,
        check="api-page",
        values=[0],
        start=BASE + timedelta(seconds=120),
    )

    run(db, end=BASE + timedelta(seconds=60))
    assert incidents(db)[0].status.value == "open"

    add_smoke_points(
        db,
        service,
        check="api-health",
        values=[0],
        start=BASE + timedelta(seconds=180),
    )
    add_smoke_points(
        db,
        service,
        check="api-page",
        values=[0],
        start=BASE + timedelta(seconds=240),
    )

    response = run(db, end=BASE + timedelta(seconds=240))
    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert item.action == "auto_resolved"
    assert incidents(db)[0].status.value == "resolved"


# --- Lookback freshness -----------------------------------------------------

def test_a_wide_window_cannot_trigger_on_old_failures(
    db, tmp_path, monkeypatch
) -> None:
    """The streak is bound to the tier cadence, not to the request window."""

    use_settings(monkeypatch, tmp_path)
    service = make_service(db)
    # Two failures five hours old.
    add_smoke_points(
        db,
        service,
        values=[1, 1],
        start=BASE - timedelta(seconds=5 * 3600),
        step_seconds=60,
    )

    response = run(
        db,
        start=BASE - timedelta(seconds=5 * 3600),
        end=BASE,
    )

    item = result_for(response, detection.RULE_SMOKE_CHECK)
    assert item.triggered is False
    assert item.action == "insufficient_sample"
    assert incidents(db) == []
