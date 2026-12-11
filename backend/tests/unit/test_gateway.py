"""Evidence gateway: CT-002, CT-003, CT-022, late results, field laundering."""

from __future__ import annotations

import hashlib

from app.domain.artifacts import Artifact, ArtifactManifest
from app.domain.proposals import EvidenceProposal, ExtractedClaim
from app.evidence.gateway import EvidenceGateway

CONTENT = b"DEVIS DE REPARATION\nMontant total TTC: 1850 EUR\n"
SHA = hashlib.sha256(CONTENT).hexdigest()


def _manifest(*arts: Artifact) -> ArtifactManifest:
    return ArtifactManifest(claim_id="CLM-T-1", run_id="run-1", artifacts=list(arts))


def _art(aid="art-1", role="repair_document", sha=SHA) -> Artifact:
    return Artifact(artifact_id=aid, claim_id="CLM-T-1", run_id="run-1", role=role, media_type="text/plain",
                    sha256=sha, byte_count=len(CONTENT))


def _proposal(claims, **over) -> EvidenceProposal:
    base = dict(claim_id="CLM-T-1", run_id="run-1", generation="g1", source_artifact_id="art-1",
                source_artifact_sha256=SHA, source_type="pdf", claims=claims, extractor_id="document-extractor",
                extractor_version="1", status="ok")
    base.update(over)
    return EvidenceProposal(**base)


AMOUNT = ExtractedClaim(field="repair_amount_total", value="1850.00", statement="Total 1850 EUR.", confidence=0.99,
                        locator="line=2")


def _gw(*arts) -> EvidenceGateway:
    gw = EvidenceGateway(claim_id="CLM-T-1", run_id="run-1", manifest=_manifest(*(arts or (_art(),))))
    for a in (arts or (_art(),)):
        gw.open_generation(a.artifact_id, "g1")
    return gw


def test_valid_proposal_is_promoted_with_provenance():
    gw = _gw()
    [ev] = gw.admit(_proposal([AMOUNT]))
    assert ev.evidence_id == "ev-doc-repair-amount-total"
    assert ev.source_ref == "artifact:art-1#line=2"
    rec = gw.sidecar().get(ev.evidence_id)
    assert rec.artifact_sha256 == SHA and rec.claim_id == "CLM-T-1"


def test_ct003_cross_claim_proposal_rejected():
    gw = _gw()
    assert gw.admit(_proposal([AMOUNT], claim_id="CLM-OTHER")) == []
    assert gw.rejections[0].reason == "cross_claim_or_run"


def test_ct022_artifact_hash_mismatch_rejected():
    gw = _gw()
    assert gw.admit(_proposal([AMOUNT], source_artifact_sha256="0" * 64)) == []
    assert gw.rejections[0].reason == "artifact_hash_mismatch"


def test_late_result_after_revocation_cannot_be_promoted():
    gw = _gw()
    gw.revoke_generation("art-1")  # stage deadline passed
    assert gw.admit(_proposal([AMOUNT])) == []
    assert gw.rejections[0].reason == "stale_or_unknown_generation"


def test_same_generation_cannot_be_admitted_twice():
    gw = _gw()
    gw.admit(_proposal([AMOUNT]))
    assert gw.admit(_proposal([AMOUNT])) == []


def test_extractor_cannot_launder_unexpected_fields():
    sneaky = ExtractedClaim(field="coverage_decision", value="covered", statement="Covered.", confidence=1,
                            locator="line=1")
    gw = _gw()
    assert gw.admit(_proposal([sneaky])) == []
    assert gw.rejections[0].reason == "field_not_allowed_for_source"


def test_wrong_value_type_rejected():
    bad = ExtractedClaim(field="repair_amount_total", value=1850.0, statement="x", confidence=1, locator="l")
    gw = _gw()
    assert gw.admit(_proposal([bad])) == []
    assert gw.rejections[0].reason == "value_type_invalid"


def test_source_type_must_match_role():
    gw = _gw(_art(role="claim_form"))
    assert gw.admit(_proposal([AMOUNT])) == []
    assert gw.rejections[0].reason == "source_type_role_mismatch"


def test_ct002_conflicting_duplicate_ids_are_removed_not_guessed():
    gw = _gw()
    other = AMOUNT.model_copy(update={"value": "999.00"})
    gw.admit(_proposal([AMOUNT, other, AMOUNT]))
    assert all(e.evidence_id != "ev-doc-repair-amount-total" for e in gw.evidence())
    assert any(r.reason == "conflicting_duplicate_evidence_id" for r in gw.rejections)


def test_two_documents_get_distinct_stable_ids():
    a1, a2 = _art("art-1"), _art("art-2")
    gw = _gw(a1, a2)
    gw.admit(_proposal([AMOUNT]))
    gw.admit(_proposal([AMOUNT], source_artifact_id="art-2"))
    assert [e.evidence_id for e in gw.evidence()] == ["ev-doc-repair-amount-total-1", "ev-doc-repair-amount-total-2"]
