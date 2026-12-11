"""Four official golden cases, end to end through isolated extractors, arbiter and validator.

expected-results.json is used here as a TEST ORACLE only.
"""

from __future__ import annotations

import pytest

from app.evidence.snapshot import official_schema_errors
from app.observability.audit import verify_chain

CASES = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]


@pytest.mark.parametrize("cid", CASES)
def test_outcome_matches_official_expectation(cid, official_runs, expected_results):
    d, exp = official_runs[cid].decision, expected_results[cid]
    assert d["coverage_decision"] == exp["coverage_decision"]
    assert d["route"] == exp["route"]
    assert d["fraud_risk"] == exp["fraud_risk"]
    assert set(exp["required_citations"]) <= set(d["clause_citations"])
    assert d["validator_status"] == "passed"
    assert d["needs_human_review"] == (exp["route"] != "automatic")


def test_clm001_amount_is_1550(official_runs):
    d = official_runs["CLM-SYN-001"].decision
    assert d["eligible_amount_eur_text"] == "1550.00" and d["eligible_amount_eur"] == 1550.0


@pytest.mark.parametrize("cid", CASES)
def test_every_citation_exists_and_snapshot_is_official(cid, official_runs):
    r = official_runs[cid]
    doc = r.snapshot.document()
    assert official_schema_errors(doc) == []
    ids = {e["evidence_id"] for e in doc["evidences"]}
    assert set(r.decision["evidence_citations"]) <= ids
    for c in r.decision["clause_citations"]:
        assert f"ev-contract-{c.lower()}" in ids


@pytest.mark.parametrize("cid", CASES)
def test_audit_chain_and_stages(cid, official_runs):
    r = official_runs[cid]
    assert verify_chain(r.audit)
    assert [s["stage"] for s in r.stages] == ["intake", "extraction", "policy", "risk", "snapshot", "arbiter",
                                              "validator", "publish"]


def test_two_modalities_feed_evidence(official_runs):
    sources = {e["source_type"] for e in official_runs["CLM-SYN-001"].snapshot.document()["evidences"]}
    assert {"form", "pdf", "contract"} <= sources


def test_clm002_missing_evidence_is_not_fraud(official_runs):
    d = official_runs["CLM-SYN-002"].decision
    assert d["fraud_score"] is None and d["fraud_status"] == "unavailable"  # unknown, never "low"
    assert "MISSING_REQUIRED_EVIDENCE" in d["reason_codes"]
    assert "fraud" not in " ".join(d["fraud_signals"]).lower()


def test_clm003_no_accusation_wording(official_runs):
    d = official_runs["CLM-SYN-003"].decision
    text = d["explanation"].lower()
    assert "not a finding of fraud" in text or "not an accusation" in text
    for bad in ("fraudulent", "committed fraud", "is a fraud", "guilty"):
        assert bad not in text


def test_clm004_contradictions_recorded_not_hidden(official_runs):
    """ADR-0002: non-material contradictions stay visible in snapshot, decision and audit trace."""
    r = official_runs["CLM-SYN-004"]
    codes = {i["code"]: i["materiality"] for i in r.snapshot.document()["consistency"]["issue_details"]}
    assert codes == {"DOCUMENT_PREDATES_INCIDENT": "non_material", "AMOUNT_MISMATCH": "non_material"}
    assert all(s.startswith("[non-material]") for s in r.decision["fraud_signals"])
    assert "NON_MATERIAL_ISSUES_RECORDED" in r.decision["reason_codes"]
    risk_events = [e for e in r.audit if e["stage"] == "risk"]
    assert {f["code"] for f in risk_events[0]["payload"]["findings"]} == set(codes)


@pytest.mark.parametrize("cid,visible", [("CLM-SYN-001", True), ("CLM-SYN-002", False), ("CLM-SYN-003", True)])
def test_images_are_analysed_and_kept_as_evidence(cid, visible, official_runs):
    doc = official_runs[cid].snapshot.document()
    imgs = [e for e in doc["evidences"] if e["attributes"]["field"] == "image_damage_observation"]
    assert len(imgs) == 1 and imgs[0]["source_type"] == "image"
    assert imgs[0]["attributes"]["value"]["damage_visible"] is visible
    agents = [s for s in official_runs[cid].stages if s["stage"] == "extraction"][0]["agents"]
    assert all(a["status"] != "failed" for a in agents), agents


def test_clm002_no_visible_damage_is_insufficient_evidence_not_fraud(official_runs):
    """Approved conditions: undetermined / human_review / unknown / C-03; observation preserved;
    'no visible damage' is a reliability finding with zero fraud weight."""
    r = official_runs["CLM-SYN-002"]
    d, doc = r.decision, r.snapshot.document()
    assert (d["decision"], d["route"], d["fraud_risk"]) == ("undetermined", "human_review", "unknown")
    assert "C-03" in d["clause_citations"] and d["fraud_score"] is None
    issue = next(i for i in doc["consistency"]["issue_details"] if i["code"] == "NO_VISIBLE_DAMAGE")
    assert issue["materiality"] in ("ambiguous", "non_material") and "not proof of fraud" in issue["explanation"]
    assert all(s["code"] != "NO_VISIBLE_DAMAGE" for s in doc["fraud"]["signal_details"])
    risk = [e for e in r.audit if e["stage"] == "risk"][0]
    assert any(f["code"] == "NO_VISIBLE_DAMAGE" for f in risk["payload"]["findings"])
