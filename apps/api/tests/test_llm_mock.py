"""Unit tests for the deterministic mock provider (no database rows created)."""

from __future__ import annotations

import json

import pytest

from app.providers.llm.base import (
    EvidenceInput,
    IncidentInput,
    InvestigationRequest,
    PromptBudget,
    ProviderTimeoutError,
    WindowInput,
)
from app.providers.llm.mock import MockInvestigationProvider


def _request(
    evidence_ids: list[str] | None = None,
    *,
    rule_id: str = "error_rate_spike",
) -> InvestigationRequest:
    ids = evidence_ids or ["ev-1", "ev-2"]
    return InvestigationRequest(
        incident=IncidentInput(
            id="incident-1",
            title="Elevated API error rate",
            severity="critical",
            status="open",
            rule_id=rule_id,
            service_name="checkout-api",
            environment="demo",
            started_at="2026-10-23T12:00:00Z",
            last_detected_at="2026-10-23T12:05:00Z",
            occurrence_count=1,
        ),
        window=WindowInput(
            start="2026-10-23T11:55:00Z",
            end="2026-10-23T12:05:00Z",
            seconds=600,
        ),
        evidence=tuple(
            EvidenceInput(
                id=evidence_id,
                type="log",
                summary="evidence data",
                timestamp="2026-10-23T12:01:00Z",
                relevance_reason="test",
            )
            for evidence_id in ids
        ),
        summary_metrics={"request_count": 20},
        prompt_version="test-v1",
        budget=PromptBudget(),
        system_prompt="system",
        user_prompt="user",
    )


def test_mock_is_deterministic_for_identical_request() -> None:
    request = _request()
    first = MockInvestigationProvider().investigate(request)
    second = MockInvestigationProvider().investigate(request)

    assert first == second
    assert json.loads(first.content) == json.loads(second.content)
    assert first.usage == second.usage


def test_mock_valid_only_cites_supplied_evidence() -> None:
    result = MockInvestigationProvider("valid").investigate(_request(["ev-1", "ev-2"]))
    payload = json.loads(result.content)

    hypotheses = payload["hypotheses"]
    assert 0 < len(hypotheses) <= 3
    cited = {
        evidence_id
        for hypothesis in hypotheses
        for key in ("supporting_evidence_ids", "contradicting_evidence_ids")
        for evidence_id in hypothesis[key]
    }
    assert cited <= {"ev-1", "ev-2"}


def test_mock_smoke_failure_has_meaningful_deterministic_cause() -> None:
    payload = json.loads(
        MockInvestigationProvider("valid")
        .investigate(_request(rule_id="smoke_check_failed"))
        .content
    )

    assert payload["hypotheses"][0]["cause"] == "deployment_failed_smoke_checks"


def test_mock_insufficient_evidence_has_no_hypotheses() -> None:
    payload = json.loads(
        MockInvestigationProvider("insufficient_evidence")
        .investigate(_request())
        .content
    )
    assert payload["hypotheses"] == []
    assert payload["conclusion"] == "insufficient_evidence"


def test_mock_invalid_reference_and_malformed_json_modes() -> None:
    invalid = json.loads(
        MockInvestigationProvider("invalid_reference")
        .investigate(_request())
        .content
    )
    assert invalid["hypotheses"][0]["supporting_evidence_ids"] == ["ev-fake-0000"]

    malformed = MockInvestigationProvider("malformed_json").investigate(_request())
    with pytest.raises(json.JSONDecodeError):
        json.loads(malformed.content)


def test_mock_timeout_mode_raises_provider_timeout() -> None:
    with pytest.raises(ProviderTimeoutError):
        MockInvestigationProvider("timeout").investigate(_request())


def test_mock_contradicting_cites_both_relationships() -> None:
    payload = json.loads(
        MockInvestigationProvider("contradicting")
        .investigate(_request(["ev-1", "ev-2"]))
        .content
    )
    hypothesis = payload["hypotheses"][0]
    assert hypothesis["supporting_evidence_ids"] == ["ev-1"]
    assert hypothesis["contradicting_evidence_ids"] == ["ev-2"]
