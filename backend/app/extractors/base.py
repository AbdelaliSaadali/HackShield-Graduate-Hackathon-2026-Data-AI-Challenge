"""Common extractor interface (architecture section 6.2)."""

from __future__ import annotations

import hashlib
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from ..domain.artifacts import Artifact
from ..domain.errors import ErrorCode, StageError
from ..domain.evidence import SourceType
from ..domain.proposals import EvidenceProposal, ExtractedClaim, ProposalStatus


class ExtractionContext(BaseModel):
    """Everything an extractor may see. No DB handle, no credentials, no paths."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str
    run_id: str
    generation: str
    artifact: Artifact
    content: bytes


class Extractor(Protocol):
    extractor_id: str
    extractor_version: str
    source_type: SourceType

    def extract(self, ctx: ExtractionContext) -> EvidenceProposal: ...


def make_proposal(
    extractor: Extractor,
    ctx: ExtractionContext,
    claims: list[ExtractedClaim],
    status: ProposalStatus,
    errors: list[StageError] | None = None,
) -> EvidenceProposal:
    return EvidenceProposal(
        claim_id=ctx.claim_id,
        run_id=ctx.run_id,
        generation=ctx.generation,
        source_artifact_id=ctx.artifact.artifact_id,
        # Hash of the bytes the extractor actually read; the gateway compares it with the manifest.
        source_artifact_sha256=hashlib.sha256(ctx.content).hexdigest(),
        source_type=extractor.source_type,
        claims=claims,
        extractor_id=extractor.extractor_id,
        extractor_version=extractor.extractor_version,
        status=status,
        errors=errors or [],
    )


def failure(extractor: Extractor, ctx: ExtractionContext, code: ErrorCode, message: str) -> EvidenceProposal:
    return make_proposal(
        extractor, ctx, [], "failed",
        [StageError(stage=extractor.extractor_id, code=code, message=message[:300],
                    artifact_id=ctx.artifact.artifact_id)],
    )
