"""Untrusted extractor output (architecture section 6.2).

A proposal is NOT evidence. Only `evidence.gateway.EvidenceGateway` may promote it.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .errors import StageError
from .evidence import SourceType

ProposalStatus = Literal["ok", "partial", "low_quality", "failed", "not_applicable"]


class ExtractedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    field: str = Field(pattern=r"^[a-z][a-z0-9_]{1,48}$")
    value: Any
    statement: str = Field(min_length=1, max_length=240)
    confidence: float = Field(ge=0.0, le=1.0)
    locator: str = Field(max_length=80)  # e.g. "#/incident/date" or "line=5"
    quality_flags: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class EvidenceProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str
    run_id: str
    generation: str  # token issued by the orchestrator for this stage attempt
    source_artifact_id: str
    source_artifact_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_type: SourceType
    claims: list[ExtractedClaim] = Field(default_factory=list)
    extractor_id: str
    extractor_version: str
    status: ProposalStatus
    errors: list[StageError] = Field(default_factory=list)
