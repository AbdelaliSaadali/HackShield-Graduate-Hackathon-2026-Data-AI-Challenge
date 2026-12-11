"""Out-of-band provenance sidecar (architecture sections 3.3 and 4.5).

Binds every promoted evidence_id to claim, run, artifact, artifact SHA-256 and extractor version.
The sidecar is not part of the arbiter's input; the validator checks it independently.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ProvenanceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str
    claim_id: str
    run_id: str
    origin: str  # "artifact" | "trusted_registry" | "derived"
    artifact_id: str | None = None
    artifact_sha256: str | None = None
    extractor_id: str | None = None
    extractor_version: str | None = None
    locator: str | None = None
    source_sha256: str | None = None  # trusted registry/contract hash for registry evidence


class ProvenanceSidecar(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str
    run_id: str
    records: tuple[ProvenanceRecord, ...]

    def get(self, evidence_id: str) -> ProvenanceRecord | None:
        return next((r for r in self.records if r.evidence_id == evidence_id), None)
