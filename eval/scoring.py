"""Ground-truth scoring for the held-out evaluation.

This module is the only reader of ``eval/labels``. The CLI imports it after
:func:`eval.harness.run_cases` has finished, so labels cannot influence the
prompt, the provider, or backend validation.

Metric definitions (also documented in ``docs/evaluation.md``):

* ``top1_accuracy`` — fraction of all cases whose rank-1 hypothesis cause is
  in the case's ``acceptable_causes``. Failed runs count as incorrect.
* ``mrr`` — mean reciprocal rank of the first acceptable hypothesis; a case
  with no acceptable hypothesis contributes 0.
* ``evidence_validity`` — fraction of cited evidence references that resolve
  to evidence linked to the incident. Backend validation rejects unknown IDs,
  so a successful run is expected to be 1.0.
* ``unsupported_claim_rate`` — fraction of persisted hypotheses whose
  supporting evidence set contains no evidence marked relevant in the labels.
  A hypothesis with no supporting evidence is unsupported.
"""

from __future__ import annotations

import re
from typing import Any

from eval.dataset import CaseInput


def _normalise(cause: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", cause.strip().lower()).strip("_")


def _acceptable(label: dict[str, Any]) -> set[str]:
    values = label.get("acceptable_causes") or [label.get("expected_root_cause")]
    return {_normalise(str(value)) for value in values if value}


def score_case(
    result: dict[str, Any],
    case: CaseInput,
    label: dict[str, Any],
) -> dict[str, Any]:
    relevant = set(label.get("relevant_evidence_keys") or [])
    acceptable = _acceptable(label)

    hypotheses = sorted(result.get("hypotheses") or [], key=lambda item: item["rank"])
    top_cause = hypotheses[0]["cause"] if hypotheses else None
    top1_correct = bool(hypotheses) and _normalise(top_cause) in acceptable

    reciprocal_rank = 0.0
    for hypothesis in hypotheses:
        if _normalise(hypothesis["cause"]) in acceptable:
            reciprocal_rank = 1.0 / float(hypothesis["rank"])
            break

    supported_claims = 0
    unsupported_claims = 0
    claim_details: list[dict[str, Any]] = []
    for hypothesis in hypotheses:
        supporting = set(hypothesis.get("supporting_evidence_keys") or [])
        supported = bool(supporting & relevant)
        if supported:
            supported_claims += 1
        else:
            unsupported_claims += 1
        claim_details.append(
            {
                "rank": hypothesis["rank"],
                "cause": hypothesis["cause"],
                "supported": supported,
                "supporting_evidence_keys": sorted(supporting),
            }
        )

    cited = [
        key
        for hypothesis in hypotheses
        for key in (
            hypothesis.get("supporting_evidence_keys") or []
        )
        + (hypothesis.get("contradicting_evidence_keys") or [])
    ]
    valid_refs = sum(1 for key in cited if key in case.evidence_keys)

    return {
        "expected_root_cause": label.get("expected_root_cause"),
        "acceptable_causes": sorted(acceptable),
        "relevant_evidence_keys": sorted(relevant),
        "distractor_evidence_keys": sorted(
            label.get("distractor_evidence_keys") or []
        ),
        "top_cause": top_cause,
        "top1_correct": top1_correct,
        "reciprocal_rank": round(reciprocal_rank, 6),
        "recall_at_3": reciprocal_rank > 0,
        "claim_count": len(hypotheses),
        "supported_claim_count": supported_claims,
        "unsupported_claim_count": unsupported_claims,
        "evidence_reference_count": len(cited),
        "valid_evidence_reference_count": valid_refs,
        "claims": claim_details,
        "notes": label.get("notes"),
    }


def aggregate(scored: list[dict[str, Any]]) -> dict[str, Any]:
    total_cases = len(scored)
    completed = sum(
        1 for item in scored if item["result"]["status"] == "completed"
    )
    failed = total_cases - completed

    correct = sum(1 for item in scored if item["score"]["top1_correct"])
    reciprocal_rank_sum = sum(
        item["score"]["reciprocal_rank"] for item in scored
    )
    recall_at_3 = sum(1 for item in scored if item["score"]["recall_at_3"])

    claims = sum(item["score"]["claim_count"] for item in scored)
    unsupported = sum(
        item["score"]["unsupported_claim_count"] for item in scored
    )
    citations = sum(
        item["score"]["evidence_reference_count"] for item in scored
    )
    valid_citations = sum(
        item["score"]["valid_evidence_reference_count"] for item in scored
    )

    def ratio(numerator: int | float, denominator: int | float) -> float:
        return round(float(numerator) / float(denominator), 6) if denominator else 0.0

    return {
        "case_count": total_cases,
        "completed_count": completed,
        "failed_count": failed,
        "top1_accuracy": ratio(correct, total_cases),
        "mrr": ratio(reciprocal_rank_sum, total_cases),
        "recall_at_3": ratio(recall_at_3, total_cases),
        "evidence_validity": ratio(valid_citations, citations)
        if citations
        else 1.0,
        "claim_count": claims,
        "supported_claim_count": claims - unsupported,
        "unsupported_claim_count": unsupported,
        "unsupported_claim_rate": ratio(unsupported, claims),
        "evidence_reference_count": citations,
        "valid_evidence_reference_count": valid_citations,
    }
