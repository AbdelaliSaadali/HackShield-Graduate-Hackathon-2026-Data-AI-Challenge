"""Official cases end to end through the API, the database and the durable worker."""

from __future__ import annotations

import hashlib
import threading

import pytest
from sqlalchemy import func, select

from app.decision.arbiter import arbitrate_canonical
from app.storage.models import AutomatedDecision, Claim, EvidenceSnapshotRow, ReviewTask

from .helpers import estimate, generated, official, submit, submit_and_process

CASES = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]


@pytest.mark.parametrize("cid", CASES)
def test_official_case_through_api_and_worker(env, cid, expected_results):
    submit_and_process(env, "alice", official(cid))
    d = env.client.get(f"/claims/{cid}/decision", headers=env.h("aude"))
    assert d.status_code == 200, d.text
    d, exp = d.json(), expected_results[cid]
    assert (d["decision"], d["route"], d["fraud_risk"]) == (exp["coverage_decision"], exp["route"], exp["fraud_risk"])
    assert set(exp["required_citations"]) <= set(d["clause_citations"])
    assert d["validator_status"] == "passed" and d["source"] == "automated"
    with env.database.session() as s:
        tasks = s.scalars(select(ReviewTask).where(ReviewTask.claim_id == cid)).all()
    assert [t.queue for t in tasks] == ([] if exp["route"] == "automatic" else [exp["route"]])


def test_clm002_rule_insufficient_visual_evidence(env):
    """Approved CLM-SYN-002 conditions: undetermined / human_review / unknown / C-03; image recorded."""
    submit_and_process(env, "alice", official("CLM-SYN-002"))
    d = env.client.get("/claims/CLM-SYN-002/decision", headers=env.h("rita")).json()
    assert (d["decision"], d["route"], d["fraud_risk"], d["fraud_score"]) == ("undetermined", "human_review",
                                                                              "unknown", None)
    assert "C-03" in d["clause_citations"]
    ev = env.client.get("/claims/CLM-SYN-002/evidence", headers=env.h("rita")).json()["evidence_store"]
    fields = {e["attributes"]["field"] for e in ev["evidences"]}
    assert "attachment_manifest" in fields  # the photo is listed, never silently dropped


def test_amount_and_snapshot_persisted_immutably(env):
    submit_and_process(env, "alice", official("CLM-SYN-001"))
    with env.database.session() as s:
        dec = s.scalar(select(AutomatedDecision).where(AutomatedDecision.claim_id == "CLM-SYN-001"))
        snap = s.get(EvidenceSnapshotRow, dec.snapshot_id)
    assert str(dec.eligible_amount_eur) == "1550.00"
    assert hashlib.sha256(snap.canonical).hexdigest() == snap.sha256
    # Replaying the arbiter on the STORED snapshot reproduces the stored decision (audit replay).
    p = arbitrate_canonical(snap.canonical)
    assert (p.disposition, p.route, str(p.eligible_amount_eur)) == (dec.disposition, dec.route, "1550.00")


def test_idempotent_replay_returns_same_claim(env):
    entry = official("CLM-SYN-001")
    r1 = submit(env, "alice", entry, key="idem-key-0001")
    r2 = submit(env, "alice", entry, key="idem-key-0001")
    assert (r1.status_code, r2.status_code) == (202, 200)
    assert r2.headers["Idempotent-Replayed"] == "true"
    assert r1.json()["job_id"] == r2.json()["job_id"] and r2.json()["replayed"] is True
    with env.database.session() as s:
        assert s.scalar(select(func.count()).select_from(Claim)) == 1


def test_same_key_different_body_is_409(env):
    assert submit(env, "alice", official("CLM-SYN-001"), key="idem-key-0002").status_code == 202
    r = submit(env, "alice", official("CLM-SYN-004"), key="idem-key-0002")
    assert r.status_code == 409 and r.json()["error"]["code"] == "idempotency_key_reused"


def test_claim_id_reuse_by_anyone_is_409_without_leaking_owner(env):
    assert submit(env, "alice", official("CLM-SYN-001")).status_code == 202
    for user in ("alice", "bob"):
        r = submit(env, user, official("CLM-SYN-001"))
        assert r.status_code == 409 and r.json()["error"]["code"] == "claim_id_unavailable"


def test_concurrent_identical_submissions_create_one_claim(env):
    entry, results = generated("CLM-RACE-1"), []
    files = [estimate()]

    def go():
        results.append(submit(env, "alice", entry, key="idem-race-0001", files=files).status_code)

    threads = [threading.Thread(target=go) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results).count(202) == 1 and set(results) <= {200, 202}
    with env.database.session() as s:
        assert s.scalar(select(func.count()).select_from(Claim)) == 1


def test_identical_request_committed_between_the_two_checks_is_a_replay_not_409(env, monkeypatch):
    """Root cause of the intermittent race test (2026-12-10): request B checks the idempotency key (not yet
    committed by A), A commits, then B sees the claim id taken and answered 409 claim_id_unavailable to
    the SAME user with the SAME key and body. Deterministic version: the first key lookup is stale."""
    from app.services import intake

    entry, files = generated("CLM-RACE-2"), [estimate()]
    assert submit(env, "alice", entry, key="idem-race-0002", files=files).status_code == 202
    real, calls = intake._existing, []

    def stale_first(*a, **k):
        calls.append(1)
        return None if len(calls) == 1 else real(*a, **k)

    monkeypatch.setattr(intake, "_existing", stale_first)
    r = submit(env, "alice", entry, key="idem-race-0002", files=files)
    assert r.status_code == 200, r.json()
    other = submit(env, "bob", entry, key="idem-race-0003", files=files)  # a different user is still refused
    assert other.status_code == 409 and other.json()["error"]["code"] == "claim_id_unavailable"


def test_invalid_submission_is_422_and_creates_nothing(env):
    r = submit(env, "alice", generated("CLM-BAD-1"), files=[("x.svg", b"<svg><script>alert(1)</script></svg>")])
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_input"
    with env.database.session() as s:
        assert s.scalar(select(func.count()).select_from(Claim)) == 0


def test_submitter_view_is_reduced(env):
    """Owners see the outcome but not fraud triage, citations or internal payloads (no tipping-off)."""
    submit_and_process(env, "alice", official("CLM-SYN-003"))
    d = env.client.get("/claims/CLM-SYN-003/decision", headers=env.h("alice")).json()
    assert d["fraud_risk"] is None and d["automated"] is None and d["clause_citations"] is None
    assert d["needs_human_review"] is True and "fraud" not in (d["explanation"] or "").lower()
    assert d["route"] == "human_review"
    staff = env.client.get("/claims/CLM-SYN-003/decision", headers=env.h("ivan")).json()
    assert staff["route"] == "fraud_review" and staff["fraud_risk"] == "high"
    for path in ("evidence", "history"):
        assert env.client.get(f"/claims/CLM-SYN-003/{path}", headers=env.h("alice")).status_code == 404


def test_submitter_automatic_result_omits_internal_findings(env):
    submit_and_process(env, "alice", official("CLM-SYN-004"))
    d = env.client.get("/claims/CLM-SYN-004/decision", headers=env.h("alice")).json()
    assert (d["decision"], d["route"]) == ("not_covered", "automatic")
    assert not d["fraud_risk"] and not d["automated"] and not d["evidence_citations"]
    assert d["explanation"] == "An automated assessment is available."
    staff = env.client.get("/claims/CLM-SYN-004/decision", headers=env.h("aude")).json()
    assert "AMOUNT_MISMATCH" in staff["explanation"]


def test_m1_cli_still_works(tmp_path):
    from app.cli import main

    assert main(["run-cases", "--claims", "data/synthetic-dataset/claims.json", "--out", str(tmp_path),
                 "--no-isolation"]) == 0
    assert (tmp_path / "example-decision.json").exists()


def test_evidence_graph_endpoint_is_staff_only_and_traceable(env):
    """Evidence graph (idea credited to team CopyPasteFC) served from stored records."""
    submit_and_process(env, "alice", official("CLM-SYN-001"))
    g = env.client.get("/claims/CLM-SYN-001/evidence-graph", headers=env.h("aude"))
    assert g.status_code == 200, g.text
    g = g.json()
    assert g["integrity"] == {"ok": True, "problems": []} and g["published"] is True
    assert {"C-01", "C-05"} <= {n["id"] for n in g["nodes"] if n["kind"] == "clause"}
    md = env.client.get("/claims/CLM-SYN-001/evidence-graph?format=markdown", headers=env.h("aude"))
    assert md.status_code == 200 and "integrity: OK" in md.text
    assert env.client.get("/claims/CLM-SYN-001/evidence-graph?format=dot", headers=env.h("aude")).text.startswith(
        "digraph")
    assert env.client.get("/claims/CLM-SYN-001/evidence-graph?format=../x", headers=env.h("aude")).status_code == 422
    assert env.client.get("/claims/CLM-SYN-001/evidence-graph", headers=env.h("alice")).status_code == 404
