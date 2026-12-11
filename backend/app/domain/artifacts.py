"""Artifacts and run manifests: opaque, claim-scoped, hashed (architecture sections 3.2 and 4.3)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ArtifactRole = Literal["claim_form", "damage_photo", "repair_document", "audio_statement"]
ArtifactStatus = Literal["accepted", "rejected"]


class Artifact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    artifact_id: str = Field(pattern=r"^art-[a-z0-9-]+$")
    claim_id: str
    run_id: str
    role: ArtifactRole
    media_type: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_count: int = Field(ge=0)
    status: ArtifactStatus = "accepted"
    # Original filename is metadata only; it is never used to build a path.
    declared_name: str | None = Field(default=None, max_length=120)


class ArtifactManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str
    run_id: str
    artifacts: list[Artifact]

    def get(self, artifact_id: str) -> Artifact | None:
        return next((a for a in self.artifacts if a.artifact_id == artifact_id), None)

    def roles(self) -> list[str]:
        return sorted({a.role for a in self.artifacts if a.status == "accepted"})
