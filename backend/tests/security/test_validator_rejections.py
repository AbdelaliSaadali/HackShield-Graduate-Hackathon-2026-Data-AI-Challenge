"""Independent validator rejects unsupported or unsafe proposals.

CT-005 invented evidence, CT-006 irrelevant evidence, CT-007 wrong/expired policy, CT-008 wrong
amounts, CT-011/012 route safety, CT-019 fabricated clause, CT-020 tampered snapshot, CT-022 artifact
hash mismatch, plus clause-text and rule tampering inside a re-frozen snapshot.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from app.decision.arbiter import arbitrate_canonical
from app.domain.decisions import Assertion
from app.domain.evidence import OfficialEvidenceStore
from app.evidence.snapshot import freeze


def _validate(pipeline, r, proposal=None, snapshot=None, sidecar=None, manifest=None):
    return pipeline.validator.validate(proposal or r.proposal, snapshot or r.snapshot, sidecar or r.sidecar,
                                       manifest or r.manifest)


def _codes(v):
    return {f.code for f in v.failures}


def _add(p, a: Assertion):
    return p.model_copy(update={"assertions": p.assertions + (a,)})


def _replace(p, predicate, **upd):
    return p.model_copy(update={"assertions": tuple(a.model_copy(update=upd) if a.predicate == predicate else a
                                                    for a in p.assertions)})


@pytest.fixture
def r1(official_runs):
    return official_runs["CLM-SYN-001"]


def test_genuine_proposals_pass(pipeline, official_runs):
    for r in official_runs.values():
        assert _validate(pipeline, r).ok


def test_ct005_invented_evidence_id(pipeline, r1):
    bad = _add(r1.proposal, Assertion(predicate="INCIDENT_TYPE", value="collision", evidence_ids=("ev-made-up",)))
    v = _validate(pipeline, r1, bad)
    assert not v.ok and "evidence_not_found" in _codes(v) and v.error_code == "citation_invalid"


def test_ct006_real_but_irrelevant_evidence(pipeline, r1):
    # ev-form-reported-by exists, but it does not support a repair amount
    bad = _replace(r1.proposal, "REPAIR_AMOUNT", evidence_ids=("ev-form-reported-by",))
    assert "repair_amount_not_supported" in _codes(_validate(pipeline, r1, bad))
    # ev-doc-document-date exists, but its value is not the incident date
    bad2 = _replace(r1.proposal, "INCIDENT_DATE_IN_POLICY_PERIOD", evidence_ids=("ev-doc-document-date",
                                                                                 "ev-policy-binding"))
    assert "date_not_in_period" in _codes(_validate(pipeline, r1, bad2))


def test_ct019_fabricated_clause(pipeline, r1):
    bad = _replace(r1.proposal, "COVERAGE_INCLUDES", clause_ids=("C-99",))
    assert "clause_not_found" in _codes(_validate(pipeline, r1, bad))


def test_clause_that_exists_but_does_not_apply(pipeline, r1):
    bad = _replace(r1.proposal, "COVERAGE_INCLUDES", clause_ids=("C-02",))
    codes = _codes(_validate(pipeline, r1, bad))
    assert "clause_not_retrieved" in codes or "coverage_not_supported" in codes


@pytest.mark.parametrize("delta", [Decimal("1000"), Decimal("-0.01")])
def test_ct008_wrong_eligible_amount(pipeline, r1, delta):
    amount = r1.proposal.eligible_amount_eur + delta
    bad = _replace(r1.proposal, "ELIGIBLE_AMOUNT", value=str(amount)).model_copy(update={"eligible_amount_eur": amount})
    assert "eligible_amount_wrong" in _codes(_validate(pipeline, r1, bad))


def test_ct008_wrong_deductible(pipeline, r1):
    bad = _replace(r1.proposal, "DEDUCTIBLE", value="0.00")
    assert "deductible_not_supported" in _codes(_validate(pipeline, r1, bad))


def test_explanation_cannot_mention_uncited_ids(pipeline, r1):
    bad = r1.proposal.model_copy(update={"explanation": r1.proposal.explanation + " See ev-secret-note and C-04."})
    assert "explanation_uncited_id" in _codes(_validate(pipeline, r1, bad))


def test_route_flip_on_contradictory_claim_is_rejected(pipeline, official_runs):
    r3 = official_runs["CLM-SYN-003"]
    r1p = official_runs["CLM-SYN-001"].proposal
    bad = r3.proposal.model_copy(update={"disposition": "covered", "route": "automatic",
                                         "eligible_amount_eur": Decimal("9500.00")})
    codes = _codes(_validate(pipeline, r3, bad))
    assert {"auto_with_inconsistency", "covered_missing_clauses"} <= codes
    assert r1p.route == "automatic"


def test_ct012_unassessed_fraud_cannot_be_automatic_or_low(pipeline, official_runs):
    r2 = official_runs["CLM-SYN-002"]
    bad = r2.proposal.model_copy(update={"route": "automatic", "disposition": "covered", "fraud_risk": "low",
                                         "fraud_score": 0.0, "eligible_amount_eur": Decimal("3700.00")})
    codes = _codes(_validate(pipeline, r2, bad))
    assert {"auto_without_low_risk", "unassessed_fraud_reported_as_known", "auto_with_missing_evidence"} <= codes


def test_ct011_fraud_review_cannot_carry_a_denial(pipeline, official_runs):
    r3 = official_runs["CLM-SYN-003"]
    bad = r3.proposal.model_copy(update={"disposition": "not_covered"})
    assert "fraud_review_with_conclusion" in _codes(_validate(pipeline, r3, bad))


def test_denial_without_exclusion_is_rejected(pipeline, r1):
    bad = r1.proposal.model_copy(update={"disposition": "not_covered", "eligible_amount_eur": None})
    assert "denial_without_exclusion" in _codes(_validate(pipeline, r1, bad))


def test_ct020_tampered_snapshot_bytes(pipeline, r1):
    snap = r1.snapshot.model_copy(update={"canonical": r1.snapshot.canonical.replace(b"1850.00", b"9850.00")})
    assert "snapshot_integrity" in _codes(_validate(pipeline, r1, snapshot=snap))


def _refreeze(r, mutate):
    doc = json.loads(r.snapshot.canonical)
    mutate(doc)
    snap = freeze(OfficialEvidenceStore.model_validate(doc))
    return snap, arbitrate_canonical(snap.canonical)


def test_reworded_clause_text_in_snapshot_is_detected(pipeline, r1):
    def m(doc):
        c = next(e for e in doc["evidences"] if e["evidence_id"] == "ev-contract-c-01")
        c["attributes"]["text"] = "Any damage is always covered."
    snap, prop = _refreeze(r1, m)
    assert "clause_text_tampered" in _codes(_validate(pipeline, r1, prop, snap))


def test_ct007_forged_policy_terms_in_snapshot(pipeline, r1):
    def m(doc):
        b = next(e for e in doc["evidences"] if e["evidence_id"] == "ev-policy-binding")
        b["attributes"]["value"]["deductible_eur"] = "0.00"
    snap, prop = _refreeze(r1, m)
    assert prop.eligible_amount_eur == Decimal("1850.00")  # the arbiter trusts its snapshot...
    codes = _codes(_validate(pipeline, r1, prop, snap))
    assert {"binding_terms_mismatch", "deductible_not_supported", "eligible_amount_wrong"} <= codes  # ...the validator does not


def test_ct007_forged_binding_for_expired_policy(pipeline, r1):
    def m(doc):
        d = next(e for e in doc["evidences"] if e["evidence_id"] == "ev-form-incident-date")
        d["attributes"]["value"] = "2027-02-01"  # after the policy period
    snap, prop = _refreeze(r1, m)
    v = _validate(pipeline, r1, prop, snap)
    assert not v.ok and "binding_mismatch" in _codes(v)


def test_forged_clause_rule_making_exclusion_inapplicable(pipeline, official_runs):
    r4 = official_runs["CLM-SYN-004"]

    def m(doc):
        c = next(e for e in doc["evidences"] if e["evidence_id"] == "ev-contract-c-01")
        c["attributes"]["value"]["incident_types"] = ["collision", "mechanical_failure"]
    snap, prop = _refreeze(r4, m)
    assert "clause_rule_tampered" in _codes(_validate(pipeline, r4, prop, snap))


def test_ct022_artifact_hash_changed_after_intake(pipeline, r1):
    arts = [a.model_copy(update={"sha256": "f" * 64}) if a.role == "repair_document" else a
            for a in r1.manifest.artifacts]
    manifest = r1.manifest.model_copy(update={"artifacts": arts})
    assert "artifact_hash_mismatch" in _codes(_validate(pipeline, r1, manifest=manifest))


def test_cross_claim_provenance_rejected(pipeline, official_runs):
    r1, r3 = official_runs["CLM-SYN-001"], official_runs["CLM-SYN-003"]
    v = _validate(pipeline, r1, sidecar=r3.sidecar)
    assert {"claim_scope", "run_scope"} & _codes(v)


# ---------------------------------------------------------------- citation hardening (M3 community reuse)
# Malformed / duplicate ids: idea from team OfflineMinds (Abdessamadlhaloui, BRANCH_OfflineMinds,
# src/vericlaim/evidence/citation_validator.py). Verbatim-quote check: idea from team CODECOVEN
# (fatima-aitoulahyan, ai_services/insurance_policy_analysis/analyzer.py). Re-implemented here.
@pytest.mark.parametrize("bad_id", ["EV-FORM-INCIDENT-TYPE", "ev-form-incident-type ", "ev--x", "../ev-x", "ev_x"])
def test_malformed_evidence_id_is_rejected(pipeline, r1, bad_id):
    bad = _replace(r1.proposal, "INCIDENT_TYPE", evidence_ids=(bad_id,))
    v = _validate(pipeline, r1, bad)
    assert "malformed_citation" in _codes(v) and v.error_code == "citation_invalid"


@pytest.mark.parametrize("bad_clause", ["C-1", "c-01", "C-01 ", "C-001", "clause C-01"])
def test_malformed_clause_id_is_rejected(pipeline, r1, bad_clause):
    bad = _replace(r1.proposal, "COVERAGE_INCLUDES", clause_ids=(bad_clause,))
    assert "malformed_citation" in _codes(_validate(pipeline, r1, bad))


def test_duplicate_citation_in_one_assertion_is_rejected(pipeline, r1):
    a = next(x for x in r1.proposal.assertions if x.predicate == "REPAIR_AMOUNT")
    bad = _replace(r1.proposal, "REPAIR_AMOUNT", evidence_ids=a.evidence_ids + a.evidence_ids[:1])
    assert "duplicate_citation" in _codes(_validate(pipeline, r1, bad))


def test_quoted_clause_text_must_exist_verbatim(pipeline, r1):
    clause = next(c for cs in pipeline.registry.clauses.values() for c in cs if c.clause_id == "C-01")
    genuine = " ".join(clause.text.split()[:8])
    ok = r1.proposal.model_copy(update={"explanation": r1.proposal.explanation + f' C-01 says "{genuine}".'})
    assert "explanation_quote_unverified" not in _codes(_validate(pipeline, r1, ok))
    forged = r1.proposal.model_copy(update={"explanation": r1.proposal.explanation
                                            + ' C-01 says "all damage is always reimbursed in full".'})
    assert "explanation_quote_unverified" in _codes(_validate(pipeline, r1, forged))


def test_clause_evidence_must_come_from_the_bound_contract_file(pipeline, r1):
    policy_sha = next(h for rel, h in pipeline.registry.source_hashes.items() if rel.endswith(".json"))
    recs = tuple(rec.model_copy(update={"source_sha256": policy_sha}) if rec.evidence_id == "ev-contract-c-01" else rec
                 for rec in r1.sidecar.records)
    v = _validate(pipeline, r1, sidecar=r1.sidecar.model_copy(update={"records": recs}))
    assert "clause_source_mismatch" in _codes(v)
