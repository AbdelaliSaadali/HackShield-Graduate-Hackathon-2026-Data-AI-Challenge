"""Canonical serialization, official-schema validation and hashing of EvidenceStore snapshots.

A snapshot is immutable: its document is stored as canonical JSON bytes, and its SHA-256 is
recomputed by every consumer (validator, publisher) before use (CT-020).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict

from ..domain.evidence import OfficialEvidenceStore
from ..paths import OFFICIAL_SCHEMA

SCHEMA_VERSION = "official-2026-12-08"


class SnapshotIntegrityError(ValueError):
    pass


def canonical_json(document: Any) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=1)
def _official_validator() -> Draft202012Validator:
    schema = json.loads(OFFICIAL_SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def official_schema_errors(document: dict[str, Any]) -> list[str]:
    """Errors of `document` against the vendored official JSON Schema (empty when valid)."""
    return [
        f"{'/'.join(str(p) for p in err.absolute_path) or '<root>'}: {err.message}"
        for err in sorted(_official_validator().iter_errors(document), key=lambda e: list(e.absolute_path))
    ]


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot_id: str
    run_id: str
    claim_id: str
    schema_version: str
    sha256: str
    canonical: bytes
    frozen_at: str

    def document(self) -> dict[str, Any]:
        return json.loads(self.canonical)

    def verify(self) -> None:
        """Raise SnapshotIntegrityError when the stored bytes no longer match the hash."""
        if sha256_hex(self.canonical) != self.sha256:
            raise SnapshotIntegrityError("snapshot hash mismatch")
        errors = official_schema_errors(self.document())
        if errors:
            raise SnapshotIntegrityError(f"snapshot violates official schema: {errors[:3]}")

    def load_store(self) -> OfficialEvidenceStore:
        self.verify()
        return OfficialEvidenceStore.model_validate_json(self.canonical)


def freeze(store: OfficialEvidenceStore) -> Snapshot:
    """Validate (Pydantic + official JSON Schema + unique IDs) and freeze a snapshot."""
    document = store.model_dump(mode="json")
    errors = official_schema_errors(document)
    if errors:
        raise SnapshotIntegrityError(f"official schema validation failed: {errors[:5]}")
    ids = [e["evidence_id"] for e in document["evidences"]]
    if len(ids) != len(set(ids)):
        raise SnapshotIntegrityError("duplicate evidence_id in snapshot")
    canonical = canonical_json(document)
    return Snapshot(
        snapshot_id=f"snap-{uuid.uuid4()}",
        run_id=store.run_id,
        claim_id=store.claim_id,
        schema_version=SCHEMA_VERSION,
        sha256=sha256_hex(canonical),
        canonical=canonical,
        frozen_at=datetime.now(UTC).isoformat(),
    )
