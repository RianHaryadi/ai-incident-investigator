"""Run the real investigation pipeline against the held-out dataset.

This module is intentionally the only place that seeds database rows. It never
imports :mod:`eval.scoring` or reads ``eval/labels``: labels are loaded by the
CLI only after every investigation has completed. That ordering is the
structural no-leakage guarantee for the prompt/inspector path.
"""

from __future__ import annotations

import os

# Force the offline baseline before any backend module reads settings. The
# evaluation is a regression test for the mock provider, never a paid-model
# benchmark. These values contain no secrets.
os.environ["LLM_PROVIDER"] = "mock"
os.environ["LLM_MOCK_MODE"] = "valid"

from datetime import datetime, timedelta, timezone  # noqa: E402
from typing import Any  # noqa: E402
from uuid import UUID  # noqa: E402

from sqlalchemy import delete, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import get_session_factory  # noqa: E402
from app.models import (  # noqa: E402
    DeploymentEvent,
    Incident,
    IncidentEvidence,
    MetricPoint,
    Service,
    TelemetryEvent,
)
from app.repositories import investigations as investigation_repository  # noqa: E402
from app.schemas.enums import Severity  # noqa: E402
from app.services.investigation import (  # noqa: E402
    create_investigation,
    execute_investigation,
)
from eval.dataset import CaseInput, EvidenceSpec  # noqa: E402

EVAL_SERVICE_PREFIX = "eval-"


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc)


def _seed_summary_metrics(
    session: Session,
    service: Service,
    incident: Incident,
    *,
    profile: str,
) -> None:
    """Insert raw telemetry used by the backend summary (not linked evidence).

    The numbers are deterministic and derived only from prompt-visible input
    (the incident rule and window), never from ground-truth labels.
    """

    window_start = incident.started_at - timedelta(seconds=300)
    window_end = max(incident.last_detected_at, incident.started_at)
    span = max(1.0, (window_end - window_start).total_seconds())

    # 20 request samples; pool-exhaustion cases still show a small error ratio.
    error_requests = 8 if profile == "error_rate_spike" else 1
    for index in range(20):
        recorded_at = window_start + timedelta(seconds=(span - 20) * index / 19)
        status_class = "5xx" if index < error_requests else "2xx"
        session.add(
            MetricPoint(
                service_id=service.id,
                metric_name="http_requests_total",
                value=1.0,
                unit="count",
                recorded_at=recorded_at,
                labels={
                    "route": "/api/checkout",
                    "method": "POST",
                    "status_class": status_class,
                },
            )
        )
        session.add(
            MetricPoint(
                service_id=service.id,
                metric_name="http_request_duration_ms",
                value=120.0 + (index * 37.0),
                unit="ms",
                recorded_at=recorded_at,
                labels={"route": "/api/checkout"},
            )
        )

    pool_values = (6.0, 7.0, 8.0, 9.0, 10.0, 10.0)
    for index, value in enumerate(pool_values):
        recorded_at = window_start + timedelta(seconds=(span - 60) * index / 5)
        session.add(
            MetricPoint(
                service_id=service.id,
                metric_name="db_pool_used",
                value=value,
                unit="connections",
                recorded_at=recorded_at,
                labels={},
            )
        )
        session.add(
            MetricPoint(
                service_id=service.id,
                metric_name="db_pool_max",
                value=10.0,
                unit="connections",
                recorded_at=recorded_at,
                labels={},
            )
        )


def _source_row(session: Session, service: Service, item: EvidenceSpec) -> Any:
    payload = item.payload
    if item.kind == "log":
        row = TelemetryEvent(
            service_id=service.id,
            event_type="log",
            severity=Severity(payload["severity"]),
            message=payload["message"],
            trace_id=payload.get("trace_id"),
            occurred_at=_utc(item.at),
            attributes=payload.get("attributes") or {},
        )
    elif item.kind == "metric":
        row = MetricPoint(
            service_id=service.id,
            metric_name=payload["metric_name"],
            value=float(payload["value"]),
            unit=payload["unit"],
            recorded_at=_utc(item.at),
            labels=payload.get("labels") or {},
        )
    else:
        row = DeploymentEvent(
            service_id=service.id,
            version=payload["version"],
            environment=service.environment,
            deployed_at=_utc(item.at),
            metadata_=payload.get("metadata") or {},
        )
    session.add(row)
    session.flush()
    return row


def _link_evidence(
    session: Session,
    incident: Incident,
    item: EvidenceSpec,
    source_row: Any,
) -> IncidentEvidence:
    link = IncidentEvidence(
        incident_id=incident.id,
        relevance_reason=item.relevance_reason,
        telemetry_event_id=source_row.id
        if item.kind == "log"
        else None,
        metric_point_id=source_row.id
        if item.kind == "metric"
        else None,
        deployment_event_id=source_row.id
        if item.kind == "deployment"
        else None,
    )
    session.add(link)
    session.flush()
    return link


def seed_case(
    session: Session, case: CaseInput
) -> tuple[Incident, dict[UUID, str], dict[str, UUID]]:
    """Insert one case. Returns incident and evidence-id/key mappings."""

    service = Service(
        name=case.service["name"], environment=case.service["environment"]
    )
    session.add(service)
    session.flush()

    incident = Incident(
        service_id=service.id,
        title=str(case.incident["title"]),
        severity=Severity(str(case.incident["severity"])),
        status=str(case.incident["status"]),
        started_at=_utc(case.incident["started_at"]),
        rule_id=str(case.incident["rule_id"]),
        occurrence_count=int(case.incident["occurrence_count"]),
        last_detected_at=_utc(case.incident["last_detected_at"]),
        fingerprint=f"eval:{case.id}",
    )
    session.add(incident)
    session.flush()

    _seed_summary_metrics(
        session,
        service,
        incident,
        profile=str(case.incident["rule_id"]),
    )

    evidence_id_by_key: dict[str, UUID] = {}
    key_by_evidence_id: dict[UUID, str] = {}
    for item in case.evidence:
        source = _source_row(session, service, item)
        link = _link_evidence(session, incident, item, source)
        evidence_id_by_key[item.key] = link.id
        key_by_evidence_id[link.id] = item.key

    return incident, key_by_evidence_id, evidence_id_by_key


def cleanup(session: Session) -> None:
    """Remove only rows created by this harness (service names ``eval-*``)."""

    session.execute(
        delete(Service).where(Service.name.like(f"{EVAL_SERVICE_PREFIX}%"))
    )
    session.commit()


def _read_result(
    session: Session,
    case: CaseInput,
    investigation_id: UUID,
    key_by_evidence_id: dict[UUID, str],
) -> dict[str, Any]:
    loaded = investigation_repository.get_investigation(session, investigation_id)
    if loaded is None:
        raise RuntimeError(f"investigation {investigation_id} disappeared")

    investigation, _incident, _service = loaded
    hypotheses = investigation_repository.list_hypotheses(
        session, investigation.id
    )
    relationships = investigation_repository.list_relationships(
        session, [hypothesis.id for hypothesis in hypotheses]
    )
    refs: dict[UUID, dict[str, list[str]]] = {
        hypothesis.id: {"supporting": [], "contradicting": []}
        for hypothesis in hypotheses
    }
    for relationship in relationships:
        refs[relationship.hypothesis_id][relationship.relationship].append(
            key_by_evidence_id.get(relationship.evidence_id, "<unknown>")
        )

    case_keys = case.evidence_keys
    cited_keys: list[str] = []
    hypothesis_rows: list[dict[str, Any]] = []
    for hypothesis in sorted(hypotheses, key=lambda item: item.rank):
        supporting = sorted(refs[hypothesis.id]["supporting"])
        contradicting = sorted(refs[hypothesis.id]["contradicting"])
        cited_keys.extend(supporting)
        cited_keys.extend(contradicting)
        hypothesis_rows.append(
            {
                "rank": hypothesis.rank,
                "cause": hypothesis.cause,
                "confidence": round(float(hypothesis.confidence), 6),
                "supporting_evidence_keys": supporting,
                "contradicting_evidence_keys": contradicting,
            }
        )

    status = getattr(investigation.status, "value", investigation.status)
    conclusion = investigation.conclusion
    invalid_refs = [key for key in cited_keys if key not in case_keys]

    return {
        "case_id": case.id,
        "status": str(status),
        "error_code": investigation.error_code,
        "conclusion": conclusion,
        "prompt_version": investigation.prompt_version,
        "hypotheses": hypothesis_rows,
        "claim_count": len(hypothesis_rows),
        "evidence_reference_count": len(cited_keys),
        "invalid_evidence_reference_count": len(invalid_refs),
        "invalid_evidence_reference_keys": invalid_refs,
    }


def run_cases(cases: list[CaseInput], *, keep_data: bool = False) -> list[dict[str, Any]]:
    """Execute every case through the real pipeline. No labels are read."""

    settings = get_settings()
    if (settings.llm_provider or "").strip().lower() != "mock":
        raise RuntimeError(
            "eval harness requires LLM_PROVIDER=mock; refusing to call a paid provider"
        )

    session = get_session_factory()()
    results: list[dict[str, Any]] = []
    try:
        cleanup(session)
        seeded: list[tuple[CaseInput, UUID, dict[UUID, str]]] = []
        for case in cases:
            incident, key_by_evidence_id, _ids = seed_case(session, case)
            session.commit()
            seeded.append((case, incident.id, key_by_evidence_id))

        for case, incident_id, key_by_evidence_id in seeded:
            created = create_investigation(session, incident_id)
            execute_investigation(created.id)
            results.append(
                _read_result(session, case, created.id, key_by_evidence_id)
            )
    finally:
        if not keep_data:
            cleanup(session)
        session.close()
    return results
