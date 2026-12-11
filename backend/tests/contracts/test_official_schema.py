"""CT-001 and contract checks on the official EvidenceStore schema."""

from __future__ import annotations

import hashlib
import json

import pytest

from app.domain.evidence import ConsistencySection, Evidence, FraudSection, OfficialEvidenceStore
from app.evidence.snapshot import SnapshotIntegrityError, freeze, official_schema_errors
from app.paths import DATA_ROOT, REPO_ROOT


def _store(**overrides) -> OfficialEvidenceStore:
    base = dict(
        claim_id="CLM-T-1",
        domain="auto",
        run_id="run-1",
        evidences=[
            Evidence(evidence_id="ev-form-incident-date", source_type="form", source_ref="artifact:art-1#/incident/date",
                     claim="Declared incident date is 2026-11-17.", confidence=1.0,
                     attributes={"field": "incident_date", "value": "2026-11-17"}),
        ],
        fraud=FraudSection(score=0.1, signals=[], status="evaluated", risk_band="low", method="rules-v1"),
        consistency=ConsistencySection(status="consistent", issues=[]),
    )
    base.update(overrides)
    return OfficialEvidenceStore(**base)


def test_official_fixture_files_are_byte_identical():
    manifest = (REPO_ROOT / "contracts" / "official-fixtures.sha256").read_text().splitlines()
    assert len(manifest) >= 13
    for line in manifest:
        digest, rel = line.split("  ", 1)
        assert hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest() == digest, rel


def test_organizer_example_store_satisfies_schema():
    doc = json.loads((DATA_ROOT / "sample-claim" / "expected-evidence-store.json").read_text())
    assert official_schema_errors(doc) == []


def test_ct001_our_store_with_extensions_satisfies_official_schema():
    snap = freeze(_store())
    assert official_schema_errors(snap.document()) == []
    snap.verify()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.pop("fraud"),
        lambda d: d.update(domain="home"),
        lambda d: d["evidences"][0].update(evidence_id="EV_bad"),
        lambda d: d["evidences"][0].update(confidence=1.5),
        lambda d: d["evidences"][0].update(source_type="video"),
        lambda d: d["consistency"].update(status="fine"),
        lambda d: d["fraud"].update(score=-0.1),
    ],
)
def test_schema_rejects_invalid_documents(mutate):
    doc = _store().model_dump(mode="json")
    mutate(doc)
    assert official_schema_errors(doc)


def test_ct002_duplicate_evidence_ids_cannot_be_frozen():
    e = _store().evidences[0]
    with pytest.raises(SnapshotIntegrityError):
        freeze(_store(evidences=[e, e]))


def test_ct020_tampered_snapshot_is_detected():
    snap = freeze(_store())
    tampered = snap.model_copy(update={"canonical": snap.canonical.replace(b"2026-11-17", b"2026-11-01")})
    with pytest.raises(SnapshotIntegrityError):
        tampered.verify()


@pytest.mark.parametrize("ref", ["/etc/passwd", "../data/x", "https://evil.example/x", "C:\\x"])
def test_source_ref_must_be_opaque(ref):
    with pytest.raises(ValueError):
        Evidence(evidence_id="ev-x", source_type="form", source_ref=ref, claim="x", confidence=1)


def test_canonical_hash_is_deterministic():
    assert freeze(_store()).sha256 == freeze(_store()).sha256
