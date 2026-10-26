"""Database-level constraints required by blueprint §5."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import (
    DeploymentEvent,
    HypothesisEvidence,
    Incident,
    IncidentEvidence,
    Investigation,
    InvestigationHypothesis,
    MetricPoint,
    Service,
    TelemetryEvent,
)
from app.schemas.enums import IncidentStatus, InvestigationStatus, Severity

NOW = datetime(2026, 10, 23, 1, 32, tzinfo=timezone.utc)


def make_service(db, name: str = "checkout-api", environment: str = "test") -> Service:
    service = Service(name=name, environment=environment)
    db.add(service)
    db.flush()
    return service


def make_incident(db, service: Service, fingerprint: str = "fp-1") -> Incident:
    incident = Incident(
        service_id=service.id,
        title="Elevated error rate",
        severity=Severity.ERROR,
        status=IncidentStatus.OPEN,
        started_at=NOW,
        fingerprint=fingerprint,
    )
    db.add(incident)
    db.flush()
    return incident


def make_event(db, service: Service) -> TelemetryEvent:
    event = TelemetryEvent(
        service_id=service.id,
        severity=Severity.ERROR,
        message="connection timeout",
        occurred_at=NOW,
    )
    db.add(event)
    db.flush()
    return event


def make_metric(db, service: Service) -> MetricPoint:
    point = MetricPoint(
        service_id=service.id,
        metric_name="db_pool_used",
        value=10.0,
        unit="connections",
        recorded_at=NOW,
    )
    db.add(point)
    db.flush()
    return point


def test_services_unique_per_name_and_environment(db) -> None:
    make_service(db, "checkout-api", "demo")
    make_service(db, "checkout-api", "staging")  # different environment: allowed

    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(Service(name="checkout-api", environment="demo"))
            db.flush()

    assert db.scalar(select(func.count()).select_from(Service)) == 2


def test_incident_evidence_requires_exactly_one_source(db) -> None:
    service = make_service(db)
    incident = make_incident(db, service)
    event = make_event(db, service)
    metric = make_metric(db, service)

    # Zero sources.
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(IncidentEvidence(incident_id=incident.id, relevance_reason="none"))
            db.flush()

    # Two sources at once.
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(
                IncidentEvidence(
                    incident_id=incident.id,
                    telemetry_event_id=event.id,
                    metric_point_id=metric.id,
                    relevance_reason="ambiguous",
                )
            )
            db.flush()

    # Exactly one source of each kind is valid.
    db.add_all(
        [
            IncidentEvidence(incident_id=incident.id, telemetry_event_id=event.id),
            IncidentEvidence(incident_id=incident.id, metric_point_id=metric.id),
        ]
    )
    db.flush()
    assert db.scalar(select(func.count()).select_from(IncidentEvidence)) == 2


def test_hypothesis_confidence_must_be_between_zero_and_one(db) -> None:
    service = make_service(db)
    incident = make_incident(db, service)
    investigation = Investigation(
        incident_id=incident.id, status=InvestigationStatus.QUEUED
    )
    db.add(investigation)
    db.flush()

    for invalid_confidence in (-0.01, 1.01):
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.add(
                    InvestigationHypothesis(
                        investigation_id=investigation.id,
                        rank=1,
                        cause="database_connection_pool_exhaustion",
                        confidence=invalid_confidence,
                    )
                )
                db.flush()

    db.add_all(
        [
            InvestigationHypothesis(
                investigation_id=investigation.id, rank=1, cause="a", confidence=0.0
            ),
            InvestigationHypothesis(
                investigation_id=investigation.id, rank=2, cause="b", confidence=1.0
            ),
        ]
    )
    db.flush()
    assert (
        db.scalar(select(func.count()).select_from(InvestigationHypothesis)) == 2
    )


def test_hypothesis_evidence_is_unique(db) -> None:
    service = make_service(db)
    incident = make_incident(db, service)
    event = make_event(db, service)
    evidence = IncidentEvidence(incident_id=incident.id, telemetry_event_id=event.id)
    investigation = Investigation(incident_id=incident.id)
    db.add_all([evidence, investigation])
    db.flush()
    hypothesis = InvestigationHypothesis(
        investigation_id=investigation.id, rank=1, cause="a", confidence=0.5
    )
    db.add(hypothesis)
    db.flush()

    db.add(
        HypothesisEvidence(
            hypothesis_id=hypothesis.id,
            evidence_id=evidence.id,
            relationship="supporting",
        )
    )
    db.flush()

    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(
                HypothesisEvidence(
                    hypothesis_id=hypothesis.id,
                    evidence_id=evidence.id,
                    relationship="contradicting",
                )
            )
            db.flush()


def test_incident_evidence_cascades_when_source_is_deleted(db) -> None:
    service = make_service(db)
    incident = make_incident(db, service)
    deployment = DeploymentEvent(
        service_id=service.id,
        version="1.0.0",
        environment="test",
        deployed_at=NOW,
    )
    db.add(deployment)
    db.flush()
    db.add(
        IncidentEvidence(incident_id=incident.id, deployment_event_id=deployment.id)
    )
    db.flush()
    assert db.scalar(select(func.count()).select_from(IncidentEvidence)) == 1

    db.delete(deployment)
    db.flush()
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(IncidentEvidence)) == 0
