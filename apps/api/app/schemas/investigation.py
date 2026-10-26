"""Investigation request/response and provider-output contracts (T5).

The provider output model is deliberately strict: unknown evidence references
are not rejected here (the service needs to report ``EVIDENCE_REFERENCE_INVALID``
specifically), but ranks, confidence ranges, hypothesis count, and duplicate
citations are validated before any row is written.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import (
    EvidenceType,
    InvestigationConclusion,
    InvestigationStatus,
)


class InvestigationHypothesisOut(BaseModel):
    """One structured hypothesis exactly as accepted from the provider."""

    model_config = ConfigDict(extra="ignore")

    # Optional so providers that follow the blueprint example (no rank field)
    # still work; the validator assigns 1..n or rejects inconsistent ranks.
    rank: int | None = Field(default=None, ge=1, le=3)
    cause: str = Field(min_length=1, max_length=500)
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=1, max_length=4_000)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    next_checks: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _validate_evidence_partition(self) -> "InvestigationHypothesisOut":
        overlap = set(self.supporting_evidence_ids) & set(
            self.contradicting_evidence_ids
        )
        if overlap:
            raise ValueError(
                "evidence cannot be both supporting and contradicting:"
                f" {sorted(overlap)}"
            )
        if len(set(self.supporting_evidence_ids)) != len(
            self.supporting_evidence_ids
        ):
            raise ValueError("supporting_evidence_ids contains duplicates")
        if len(set(self.contradicting_evidence_ids)) != len(
            self.contradicting_evidence_ids
        ):
            raise ValueError("contradicting_evidence_ids contains duplicates")
        return self


class InvestigationOutput(BaseModel):
    """Validated JSON object returned by a provider."""

    model_config = ConfigDict(extra="ignore")

    summary: str = Field(min_length=1, max_length=4_000)
    hypotheses: list[InvestigationHypothesisOut] = Field(
        default_factory=list, max_length=3
    )
    conclusion: InvestigationConclusion
    requires_human_review: bool

    @model_validator(mode="after")
    def _normalise_ranks(self) -> "InvestigationOutput":
        if not self.hypotheses:
            return self
        provided = [item.rank for item in self.hypotheses]
        if any(rank is not None for rank in provided):
            expected = list(range(1, len(self.hypotheses) + 1))
            if any(rank is None for rank in provided) or sorted(
                rank for rank in provided if rank is not None
            ) != expected:
                raise ValueError(
                    "hypothesis ranks must be unique and contiguous from 1 to n"
                )
        else:
            for index, item in enumerate(self.hypotheses, start=1):
                item.rank = index
        return self


class InvestigationCreateOut(BaseModel):
    id: UUID
    status: InvestigationStatus


class InvestigationOut(BaseModel):
    id: UUID
    incident_id: UUID
    status: InvestigationStatus
    provider: str | None
    model: str | None
    prompt_version: str | None
    summary: str | None
    conclusion: InvestigationConclusion | None
    requires_human_review: bool
    error_code: str | None
    latency_ms: int | None
    usage: dict[str, int] | None
    created_at: datetime


class InvestigationEvidenceOut(BaseModel):
    id: UUID
    type: EvidenceType
    summary: str
    timestamp: datetime
    relevance_reason: str | None


class InvestigationHypothesisDetail(BaseModel):
    id: UUID
    rank: int
    cause: str
    confidence: float
    rationale: str | None
    next_checks: list[str]
    supporting_evidence_ids: list[UUID]
    contradicting_evidence_ids: list[UUID]


class InvestigationDetailOut(InvestigationOut):
    hypotheses: list[InvestigationHypothesisDetail] = Field(default_factory=list)
    evidence: list[InvestigationEvidenceOut] = Field(default_factory=list)


class InvestigationListResponse(BaseModel):
    items: list[InvestigationOut]
    total: int
