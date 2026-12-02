"""Deterministic, offline investigation provider for tests and demos.

Modes are selected with the constructor or ``LLM_MOCK_MODE``:

``valid`` (default)
    At most three hypotheses whose evidence IDs all come from the request.
``insufficient_evidence``
    A successful report with no hypotheses and the matching conclusion.
``invalid_reference``
    A well-formed report that cites a fabricated evidence ID; the backend must
    reject it before persisting anything.
``malformed_json``
    An invalid JSON document, exercising the parse/validation failure path.
``timeout``
    Raises :class:`ProviderTimeoutError` without touching the network.
``contradicting``
    A hypothesis that cites both supporting and contradicting evidence.

The same request always produces byte-identical output (``json.dumps`` with
sorted keys), and token usage is derived deterministically from prompt/output
length. This is a regression fixture, not a claim about model quality.
"""

from __future__ import annotations

import json
import os
from typing import Any

from app.providers.llm.base import (
    InvestigationProvider,
    InvestigationRequest,
    InvestigationResult,
    ProviderConfigurationError,
    ProviderTimeoutError,
)

MOCK_PROVIDER_NAME = "mock"
DEFAULT_MOCK_MODEL = "mock-model"

VALID_MODES = (
    "valid",
    "insufficient_evidence",
    "invalid_reference",
    "malformed_json",
    "timeout",
    "contradicting",
)


def _cause_for_rule(rule_id: str) -> str:
    if rule_id == "db_pool_exhaustion":
        return "database_connection_pool_exhaustion"
    if rule_id == "error_rate_spike":
        return "upstream_dependency_error"
    if rule_id == "latency_spike":
        return "downstream_latency_or_saturation"
    if rule_id == "deploy_regression":
        return "deployment_introduced_regression"
    if rule_id == "smoke_check_failed":
        return "deployment_failed_smoke_checks"
    return "unclassified_service_degradation"


def _output_valid(request: InvestigationRequest) -> dict[str, Any]:
    ids = request.evidence_ids
    if not ids:
        return _output_insufficient(request)

    hypotheses: list[dict[str, Any]] = [
        {
            "rank": 1,
            "cause": _cause_for_rule(request.incident.rule_id),
            "confidence": 0.82,
            "rationale": (
                "Mock provider: the strongest available evidence is consistent"
                " with this cause; validate against the cited records."
            ),
            "supporting_evidence_ids": ids[:2],
            "contradicting_evidence_ids": [],
            "next_checks": [
                "Inspect the cited evidence records",
                "Compare with the pre-incident baseline",
            ],
        }
    ]
    if len(ids) >= 2:
        hypotheses.append(
            {
                "rank": 2,
                "cause": "capacity_or_configuration_drift",
                "confidence": 0.41,
                "rationale": (
                    "Mock provider: a secondary explanation kept deliberately"
                    " lower confidence."
                ),
                "supporting_evidence_ids": [ids[1]],
                "contradicting_evidence_ids": [],
                "next_checks": ["Review recent configuration changes"],
            }
        )
    return {
        "summary": (
            f"Mock analysis of {len(ids)} evidence item(s) for"
            f" {request.incident.title}."
        ),
        "hypotheses": hypotheses[: request.max_hypotheses],
        "conclusion": "likely_cause",
        "requires_human_review": True,
    }


def _output_insufficient(request: InvestigationRequest) -> dict[str, Any]:
    return {
        "summary": (
            "Mock provider: the provided evidence is insufficient to support"
            " a specific cause."
        ),
        "hypotheses": [],
        "conclusion": "insufficient_evidence",
        "requires_human_review": True,
    }


def _output_invalid_reference(request: InvestigationRequest) -> dict[str, Any]:
    return {
        "summary": "Mock report citing an evidence ID that was never provided.",
        "hypotheses": [
            {
                "rank": 1,
                "cause": "fabricated_evidence_reference",
                "confidence": 0.66,
                "rationale": "This ID must fail backend validation.",
                "supporting_evidence_ids": ["ev-fake-0000"],
                "contradicting_evidence_ids": [],
                "next_checks": ["Should never be persisted"],
            }
        ],
        "conclusion": "likely_cause",
        "requires_human_review": True,
    }


def _output_contradicting(request: InvestigationRequest) -> dict[str, Any]:
    ids = request.evidence_ids
    if not ids:
        return _output_insufficient(request)
    supporting = [ids[0]]
    contradicting = [ids[-1]] if len(ids) > 1 and ids[-1] != ids[0] else []
    return {
        "summary": (
            "Mock provider: evidence points in two directions, so confidence"
            " is reduced."
        ),
        "hypotheses": [
            {
                "rank": 1,
                "cause": _cause_for_rule(request.incident.rule_id),
                "confidence": 0.55,
                "rationale": (
                    "Some evidence supports this cause while another record"
                    " contradicts it."
                ),
                "supporting_evidence_ids": supporting,
                "contradicting_evidence_ids": contradicting,
                "next_checks": ["Resolve the contradicting evidence first"],
            }
        ],
        "conclusion": "possible_cause",
        "requires_human_review": True,
    }


class MockInvestigationProvider(InvestigationProvider):
    """Deterministic provider. It performs no I/O and never reads the network."""

    name = MOCK_PROVIDER_NAME

    def __init__(self, mode: str | None = None, model: str | None = None) -> None:
        self.mode = (mode or os.environ.get("LLM_MOCK_MODE") or "valid").strip().lower()
        if self.mode not in VALID_MODES:
            raise ProviderConfigurationError(
                f"Unsupported LLM_MOCK_MODE {self.mode!r}; choose one of"
                f" {', '.join(VALID_MODES)}",
                code="LLM_MOCK_MODE_INVALID",
            )
        self.model = model or DEFAULT_MOCK_MODEL

    def investigate(self, request: InvestigationRequest) -> InvestigationResult:
        if self.mode == "timeout":
            raise ProviderTimeoutError("Mock provider simulated a timeout")

        if self.mode == "malformed_json":
            content = '{"summary": "truncated", "hypotheses": ['
        elif self.mode == "insufficient_evidence":
            content = json.dumps(_output_insufficient(request), sort_keys=True)
        elif self.mode == "invalid_reference":
            content = json.dumps(_output_invalid_reference(request), sort_keys=True)
        elif self.mode == "contradicting":
            content = json.dumps(_output_contradicting(request), sort_keys=True)
        else:
            content = json.dumps(_output_valid(request), sort_keys=True)

        prompt_chars = len(request.system_prompt) + len(request.user_prompt)
        usage = {
            "prompt_tokens": max(1, prompt_chars // 4),
            "completion_tokens": max(1, len(content) // 4),
        }
        return InvestigationResult(
            content=content,
            provider=self.name,
            model=self.model,
            usage=usage,
        )
