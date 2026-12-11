"""Human review queue and reviewer decisions; the automated decision is never overwritten."""

from __future__ import annotations

import threading

import pytest
from sqlalchemy import select

from app.storage.models import AutomatedDecision, ReviewAction

from .helpers import official, submit_and_process


def _task(env, user, claim_id):
    tasks = env.client.get("/review/tasks", headers=env.h(user)).json()
    return next(t for t in tasks if t["claim_id"] == claim_id)


def _claim(env, user, task):
    r = env.client.post(f"/review/tasks/{task['task_id']}/claim", headers=env.h(user),
                        json={"expected_version": task["version"]})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def clm002(env):
    submit_and_process(env, "alice", official("CLM-SYN-002"))
    return _task(env, "rita", "CLM-SYN-002")


def test_override_is_appended_and_automated_decision_is_untouched(env, clm002):
    with env.database.session() as s:
        before = s.scalar(select(AutomatedDecision).where(AutomatedDecision.claim_id == "CLM-SYN-002"))
        before = (before.decision_id, before.disposition, before.route, before.payload)
    t = _claim(env, "rita", clm002)
    r = env.client.post(f"/review/tasks/{t['task_id']}/decision", headers=env.h("rita"), json={
        "expected_version": t["version"], "action": "override", "final_disposition": "covered",
        "eligible_amount": "3700.00", "reason": "Repair invoice received by phone and verified against the policy.",
        "cited_evidence_ids": ["ev-policy-binding", "ev-form-incident-type"], "cited_clause_ids": ["C-03"]})
    assert r.status_code == 200, r.text
    with env.database.session() as s:
        after = s.scalar(select(AutomatedDecision).where(AutomatedDecision.claim_id == "CLM-SYN-002"))
        assert (after.decision_id, after.disposition, after.route, after.payload) == before
    h = env.client.get("/claims/CLM-SYN-002/history", headers=env.h("rita")).json()
    assert [a["disposition"] for a in h["automated_decisions"]] == ["undetermined"]
    assert [a["action"] for a in h["review_actions"]] == ["claim", "override"]
    assert h["effective"]["source"] == "human_review" and h["effective"]["decision"] == "covered"
    owner = env.client.get("/claims/CLM-SYN-002/decision", headers=env.h("alice")).json()
    assert (owner["source"], owner["decision"], owner["eligible_amount_eur"]) == ("human_review", "covered", "3700.00")
    assert owner["claim_status"] == "resolved"


def test_stale_version_is_409(env, clm002):
    t = _claim(env, "rita", clm002)
    r = env.client.post(f"/review/tasks/{t['task_id']}/decision", headers=env.h("rita"), json={
        "expected_version": t["version"] - 1, "action": "request_information", "reason": "Need the repair estimate."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "version_conflict"


def test_two_reviewers_racing_for_one_task(env, clm002):
    with env.database.session() as s:
        from app.services import accounts

        accounts.create_user(s, "rex", "correct-horse-battery-staple", "reviewer")
    with env.database.session() as s:
        env.tokens["rex"], _, _ = accounts.login(s, env.settings, "rex", "correct-horse-battery-staple")
    codes = []

    def go(user):
        codes.append(env.client.post(f"/review/tasks/{clm002['task_id']}/claim", headers=env.h(user),
                                     json={"expected_version": clm002["version"]}).status_code)

    ts = [threading.Thread(target=go, args=(u,)) for u in ("rita", "rex")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(codes) == [200, 409]


@pytest.mark.parametrize("body,code", [
    ({"action": "override", "final_disposition": "covered", "eligible_amount": "10", "reason": "too short",
      "cited_evidence_ids": ["ev-policy-binding"]}, "invalid_input"),
    ({"action": "override", "final_disposition": "not_covered", "reason": "A sufficiently long written reason here.",
      "cited_evidence_ids": ["ev-invented-by-reviewer"]}, "citation_invalid"),
    ({"action": "override", "final_disposition": "not_covered", "reason": "A sufficiently long written reason here.",
      "cited_evidence_ids": ["ev-policy-binding"], "cited_clause_ids": ["C-99"]}, "citation_invalid"),
    ({"action": "override", "final_disposition": "not_covered", "reason": "A sufficiently long written reason here.",
      "cited_evidence_ids": []}, "invalid_input"),
    ({"action": "confirm", "cited_evidence_ids": ["ev-policy-binding"]}, "invalid_input"),  # nothing to confirm
    ({"action": "override", "final_disposition": "covered", "reason": "A sufficiently long written reason here.",
      "cited_evidence_ids": ["ev-policy-binding"]}, "invalid_input"),  # covered without amount
])
def test_unsupported_reviewer_decisions_rejected(env, clm002, body, code):
    t = _claim(env, "rita", clm002)
    r = env.client.post(f"/review/tasks/{t['task_id']}/decision", headers=env.h("rita"),
                        json={"expected_version": t["version"], **body})
    assert r.status_code == 422 and r.json()["error"]["code"] == code
    with env.database.session() as s:
        assert [a.action for a in s.scalars(select(ReviewAction))] == ["claim"]


def test_decide_without_claiming_is_409(env, clm002):
    r = env.client.post(f"/review/tasks/{clm002['task_id']}/decision", headers=env.h("rita"), json={
        "expected_version": clm002["version"], "action": "request_information", "reason": "Need the estimate."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "task_not_claimed"


def test_request_information_reopens_task(env, clm002):
    t = _claim(env, "rita", clm002)
    r = env.client.post(f"/review/tasks/{t['task_id']}/decision", headers=env.h("rita"), json={
        "expected_version": t["version"], "action": "request_information", "reason": "Please upload the estimate."})
    assert r.status_code == 200
    again = _task(env, "rita", "CLM-SYN-002")
    assert again["status"] == "open" and again["assigned_to"] is None and again["version"] == t["version"] + 1


def test_fraud_queue_is_for_investigators_only(env):
    submit_and_process(env, "alice", official("CLM-SYN-003"))
    assert env.client.get("/review/tasks?queue=fraud_review", headers=env.h("rita")).status_code == 403
    assert all(t["claim_id"] != "CLM-SYN-003" for t in env.client.get("/review/tasks", headers=env.h("rita")).json())
    t = _task(env, "ivan", "CLM-SYN-003")
    assert t["queue"] == "fraud_review"
    assert env.client.post(f"/review/tasks/{t['task_id']}/claim", headers=env.h("rita"),
                           json={"expected_version": t["version"]}).status_code == 404
    assert env.client.get("/claims/CLM-SYN-003", headers=env.h("rita")).status_code == 404
    t = _claim(env, "ivan", t)
    r = env.client.post(f"/review/tasks/{t['task_id']}/decision", headers=env.h("ivan"), json={
        "expected_version": t["version"], "action": "override", "final_disposition": "not_covered",
        "reason": "Estimate predates the incident; policyholder could not explain.",
        "cited_evidence_ids": ["ev-doc-document-date", "ev-form-incident-date"], "cited_clause_ids": ["C-04"]})
    assert r.status_code == 200, r.text


def test_segregation_of_duties_own_claim(env):
    from .helpers import submit

    assert submit(env, "adam", official("CLM-SYN-002")).status_code == 202
    assert env.worker().drain() == ["succeeded"]
    t = _task(env, "adam", "CLM-SYN-002")
    r = env.client.post(f"/review/tasks/{t['task_id']}/claim", headers=env.h("adam"),
                        json={"expected_version": t["version"]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "own_claim"


def test_auditor_cannot_decide(env, clm002):
    r = env.client.post(f"/review/tasks/{clm002['task_id']}/claim", headers=env.h("aude"),
                        json={"expected_version": clm002["version"]})
    assert r.status_code == 404
    assert env.client.get("/review/tasks", headers=env.h("aude")).status_code == 403
