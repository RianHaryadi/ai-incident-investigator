"""Strict loader for the held-out evaluation dataset.

Only model-visible inputs are loaded here: incident metadata, the service, and
the evidence set. Ground-truth labels are deliberately stored in a separate
directory (``eval/labels``) and are never read by this module.

The loader rejects unknown keys. That is a structural data-leakage guard: a
case file cannot smuggle ``expected_root_cause`` or similar label fields into
the prompt-building path, because those keys are not part of the allowed
schema.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CASE_DIR = Path(__file__).resolve().parent / "cases"
LABEL_DIR = Path(__file__).resolve().parent / "labels"

CASE_TOP_LEVEL_KEYS = {"id", "description", "incident", "service", "evidence"}
INCIDENT_KEYS = {
    "title",
    "severity",
    "status",
    "rule_id",
    "occurrence_count",
    "started_at",
    "last_detected_at",
}
SERVICE_KEYS = {"name", "environment"}
EVIDENCE_COMMON_KEYS = {"key", "kind", "at", "relevance_reason"}
EVIDENCE_KEYS = {
    "log": EVIDENCE_COMMON_KEYS
    | {"severity", "message", "trace_id", "attributes"},
    "metric": EVIDENCE_COMMON_KEYS
    | {"metric_name", "value", "unit", "labels"},
    "deployment": EVIDENCE_COMMON_KEYS | {"version", "metadata"},
}
ALLOWED_SEVERITIES = {"debug", "info", "warning", "error", "critical"}


class DatasetError(ValueError):
    """Raised when a case or label file violates the evaluation contract."""


@dataclass(frozen=True)
class EvidenceSpec:
    key: str
    kind: str
    at: datetime
    relevance_reason: str | None
    payload: dict[str, Any]


@dataclass(frozen=True)
class CaseInput:
    id: str
    description: str
    incident: dict[str, Any]
    service: dict[str, str]
    evidence: tuple[EvidenceSpec, ...]
    path: Path

    @property
    def evidence_keys(self) -> set[str]:
        return {item.key for item in self.evidence}


def _parse_ts(value: Any, *, context: str) -> datetime:
    if not isinstance(value, str):
        raise DatasetError(f"{context}: timestamp must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DatasetError(f"{context}: invalid timestamp {value!r}: {exc}") from None
    if parsed.tzinfo is None:
        raise DatasetError(f"{context}: timestamp must include an explicit timezone")
    return parsed.astimezone(timezone.utc)


def _require_mapping(value: Any, *, context: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DatasetError(f"{context}: expected an object")
    return value


def _reject_unknown_keys(payload: dict[str, Any], allowed: set[str], *, context: str) -> None:
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise DatasetError(
            f"{context}: unknown key(s) {unknown}; allowed keys are {sorted(allowed)}"
        )


def parse_case(payload: Any, *, path: Path) -> CaseInput:
    data = _require_mapping(payload, context=str(path))
    _reject_unknown_keys(data, CASE_TOP_LEVEL_KEYS, context=f"{path}:case")

    case_id = data.get("id")
    if not isinstance(case_id, str) or not case_id.strip():
        raise DatasetError(f"{path}: id must be a non-empty string")
    if not case_id.startswith("eval-"):
        raise DatasetError(f"{path}: id must start with 'eval-' (got {case_id!r})")

    description = data.get("description", "")
    if not isinstance(description, str):
        raise DatasetError(f"{path}: description must be a string")

    incident = _require_mapping(data.get("incident"), context=f"{path}:incident")
    _reject_unknown_keys(incident, INCIDENT_KEYS, context=f"{path}:incident")
    for key in ("title", "severity", "status", "rule_id"):
        if not isinstance(incident.get(key), str) or not incident[key]:
            raise DatasetError(f"{path}: incident.{key} must be a non-empty string")
    if incident["severity"] not in ALLOWED_SEVERITIES:
        raise DatasetError(f"{path}: unknown severity {incident['severity']!r}")
    occurrence_count = incident.get("occurrence_count")
    if not isinstance(occurrence_count, int) or occurrence_count < 1:
        raise DatasetError(f"{path}: incident.occurrence_count must be a positive integer")
    for key in ("started_at", "last_detected_at"):
        incident[key] = _parse_ts(incident[key], context=f"{path}:incident.{key}")
    if incident["last_detected_at"] < incident["started_at"]:
        raise DatasetError(f"{path}: last_detected_at must not precede started_at")

    service = _require_mapping(data.get("service"), context=f"{path}:service")
    _reject_unknown_keys(service, SERVICE_KEYS, context=f"{path}:service")
    for key in SERVICE_KEYS:
        if not isinstance(service.get(key), str) or not service[key]:
            raise DatasetError(f"{path}: service.{key} must be a non-empty string")
    if not service["name"].startswith("eval-"):
        raise DatasetError(
            f"{path}: service.name must start with 'eval-' for safe cleanup"
        )

    raw_evidence = data.get("evidence")
    if not isinstance(raw_evidence, list) or len(raw_evidence) < 2:
        raise DatasetError(f"{path}: evidence must be a list with at least 2 items")

    evidence: list[EvidenceSpec] = []
    seen_keys: set[str] = set()
    for index, raw in enumerate(raw_evidence):
        item = _require_mapping(raw, context=f"{path}:evidence[{index}]")
        kind = item.get("kind")
        if kind not in EVIDENCE_KEYS:
            raise DatasetError(
                f"{path}:evidence[{index}]: kind must be one of {sorted(EVIDENCE_KEYS)}"
            )
        _reject_unknown_keys(
            item, EVIDENCE_KEYS[str(kind)], context=f"{path}:evidence[{index}]"
        )
        key = item.get("key")
        if not isinstance(key, str) or not key:
            raise DatasetError(f"{path}:evidence[{index}]: key must be non-empty")
        if key in seen_keys:
            raise DatasetError(f"{path}: duplicate evidence key {key!r}")
        seen_keys.add(key)
        at = _parse_ts(item.get("at"), context=f"{path}:evidence[{index}].at")
        reason = item.get("relevance_reason")
        if reason is not None and not isinstance(reason, str):
            raise DatasetError(
                f"{path}:evidence[{index}].relevance_reason must be a string or null"
            )

        payload = {
            name: value
            for name, value in item.items()
            if name not in EVIDENCE_COMMON_KEYS
        }
        if kind == "log":
            if not isinstance(payload.get("message"), str) or not payload["message"]:
                raise DatasetError(
                    f"{path}:evidence[{index}]: log requires a non-empty message"
                )
            severity = payload.get("severity")
            if severity not in ALLOWED_SEVERITIES:
                raise DatasetError(
                    f"{path}:evidence[{index}]: invalid log severity {severity!r}"
                )
        elif kind == "metric":
            for name in ("metric_name", "unit"):
                if not isinstance(payload.get(name), str) or not payload[name]:
                    raise DatasetError(
                        f"{path}:evidence[{index}]: metric requires {name}"
                    )
            if not isinstance(payload.get("value"), (int, float)):
                raise DatasetError(
                    f"{path}:evidence[{index}]: metric value must be numeric"
                )
        else:
            version = payload.get("version")
            if not isinstance(version, str) or not version:
                raise DatasetError(
                    f"{path}:evidence[{index}]: deployment requires a version"
                )

        evidence.append(
            EvidenceSpec(
                key=key,
                kind=str(kind),
                at=at,
                relevance_reason=reason,
                payload=payload,
            )
        )

    return CaseInput(
        id=case_id,
        description=description,
        incident=incident,
        service={"name": service["name"], "environment": service["environment"]},
        evidence=tuple(evidence),
        path=path,
    )


def load_cases(directory: Path | None = None) -> list[CaseInput]:
    directory = directory or CASE_DIR
    paths = sorted(directory.glob("*.json"))
    if not paths:
        raise DatasetError(f"no case files found in {directory}")

    cases = [parse_case(json.loads(path.read_text()), path=path) for path in paths]
    ids = [case.id for case in cases]
    if len(ids) != len(set(ids)):
        raise DatasetError("case ids must be unique")
    return cases


def load_labels(directory: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load ground truth. Callers must load this *after* model execution."""

    directory = directory or LABEL_DIR
    labels: dict[str, dict[str, Any]] = {}
    for path in sorted(directory.glob("*.json")):
        payload = json.loads(path.read_text())
        if not isinstance(payload, dict):
            raise DatasetError(f"{path}: label must be an object")
        case_id = payload.get("case_id")
        if not isinstance(case_id, str) or not case_id:
            raise DatasetError(f"{path}: missing case_id")
        if case_id in labels:
            raise DatasetError(f"{path}: duplicate label for {case_id}")
        labels[case_id] = payload
    return labels
