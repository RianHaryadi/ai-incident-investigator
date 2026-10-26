"""Unit tests for metric math, independent of PostgreSQL."""

from __future__ import annotations

from dataclasses import dataclass

from eval.scoring import aggregate, score_case


@dataclass
class _Case:
    id: str = "eval-test"
    evidence_keys: set[str] = frozenset({"a", "b", "c"})  # type: ignore[assignment]


def _result(hypotheses: list[dict], status: str = "completed") -> dict:
    cited = [
        key
        for hypothesis in hypotheses
        for key in hypothesis["supporting_evidence_keys"]
    ]
    return {
        "case_id": "eval-test",
        "status": status,
        "error_code": None,
        "conclusion": "likely_cause",
        "hypotheses": hypotheses,
        "claim_count": len(hypotheses),
        "evidence_reference_count": len(cited),
        "invalid_evidence_reference_count": 0,
    }


def _label() -> dict:
    return {
        "case_id": "eval-test",
        "expected_root_cause": "root_cause_a",
        "acceptable_causes": ["root_cause_a"],
        "relevant_evidence_keys": ["a"],
        "distractor_evidence_keys": ["b", "c"],
    }


def test_top1_and_mrr() -> None:
    correct = _result(
        [
            {
                "rank": 1,
                "cause": "root_cause_a",
                "confidence": 0.8,
                "supporting_evidence_keys": ["a"],
                "contradicting_evidence_keys": [],
            }
        ]
    )
    score = score_case(correct, _Case(), _label())
    assert score["top1_correct"] is True
    assert score["reciprocal_rank"] == 1.0
    assert score["unsupported_claim_count"] == 0


def test_rank2_match_gives_half_mrr() -> None:
    result = _result(
        [
            {
                "rank": 1,
                "cause": "wrong",
                "confidence": 0.8,
                "supporting_evidence_keys": ["a"],
                "contradicting_evidence_keys": [],
            },
            {
                "rank": 2,
                "cause": "root_cause_a",
                "confidence": 0.3,
                "supporting_evidence_keys": ["a"],
                "contradicting_evidence_keys": [],
            },
        ]
    )
    score = score_case(result, _Case(), _label())
    assert score["top1_correct"] is False
    assert score["reciprocal_rank"] == 0.5
    assert score["recall_at_3"] is True


def test_unsupported_claim_uses_distractor_only_support() -> None:
    result = _result(
        [
            {
                "rank": 1,
                "cause": "root_cause_a",
                "confidence": 0.8,
                "supporting_evidence_keys": ["b"],
                "contradicting_evidence_keys": [],
            },
            {
                "rank": 2,
                "cause": "other",
                "confidence": 0.2,
                "supporting_evidence_keys": [],
                "contradicting_evidence_keys": [],
            },
        ]
    )
    score = score_case(result, _Case(), _label())
    assert score["supported_claim_count"] == 0
    assert score["unsupported_claim_count"] == 2
    assert score["top1_correct"] is True


def test_failed_case_counts_as_incorrect() -> None:
    result = _result([], status="failed")
    scored = [
        {
            "case_id": "eval-test",
            "result": result,
            "score": score_case(result, _Case(), _label()),
        }
    ]
    metrics = aggregate(scored)
    assert metrics["top1_accuracy"] == 0.0
    assert metrics["mrr"] == 0.0
    assert metrics["failed_count"] == 1
