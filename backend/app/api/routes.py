"""HTTP routes. Every claim route goes through `claim_access`; every mutation is audited by its service."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, Response, UploadFile
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..services import accounts, intake, review
from ..services.errors import Forbidden, Invalid, NotFound
from ..storage import audit as audit_store
from ..storage.models import (
    AuditEvent,
    AutomatedDecision,
    Claim,
    EvidenceSnapshotRow,
    ProcessingJob,
    ReviewTask,
    User,
)
from . import schemas as S
from .deps import (
    STAFF,
    Container,
    RateLimiter,
    bearer,
    claim_access,
    container,
    current_user,
    limiter,
    require,
    session,
)

router = APIRouter()
DB = Annotated[Session, Depends(session)]
Me = Annotated[User, Depends(current_user)]
IDEM = re.compile(r"^[A-Za-z0-9._:-]{8,80}$")
ERRORS = {code: {"model": S.ErrorResponse} for code in (401, 403, 404, 409, 413, 422, 429)}


def _money(v) -> str | None:
    return str(v) if v is not None else None


# ---------------------------------------------------------------- health
@router.get("/health", tags=["ops"], summary="Liveness (no dependencies)")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", tags=["ops"], summary="Readiness: database reachable")
def ready(db: DB) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ready"}


# ---------------------------------------------------------------- auth
@router.post("/auth/token", response_model=S.TokenResponse, tags=["auth"], responses=ERRORS,
             summary="Exchange username/password for a bearer token")
def login(body: S.LoginRequest, request: Request, db: DB, c: Container = Depends(container),
          rl: RateLimiter = Depends(limiter)):
    rl.hit(f"login:{request.client.host if request.client else '-'}", limit=10)
    token, expires, user = accounts.login(db, c.settings, body.username, body.password)
    return S.TokenResponse(access_token=token, expires_at=expires, role=user.role)


@router.post("/auth/logout", status_code=204, tags=["auth"], responses=ERRORS, summary="Revoke the current token")
def logout(request: Request, user: Me, db: DB) -> Response:
    accounts.revoke_token(db, bearer(request), user)
    return Response(status_code=204)


@router.get("/me", response_model=S.Me, tags=["auth"], responses=ERRORS)
def me(user: Me):
    return S.Me(user_id=user.user_id, username=user.username, role=user.role)


@router.post("/admin/users", response_model=S.Me, status_code=201, tags=["admin"], responses=ERRORS,
             summary="Create a user (admin only)")
def create_user(body: S.CreateUserRequest, db: DB, admin: Annotated[User, Depends(require("admin"))]):
    u = accounts.create_user(db, body.username, body.password, body.role, actor=f"user:{admin.user_id}")
    return S.Me(user_id=u.user_id, username=u.username, role=u.role)


# ---------------------------------------------------------------- claims
@router.post("/claims", response_model=S.ClaimAccepted, status_code=202, tags=["claims"], responses=ERRORS,
             summary="Submit a claim (form JSON + attachments). Requires an Idempotency-Key header.")
async def submit(response: Response, db: DB, user: Annotated[User, Depends(require("submitter", "admin"))],
                 claim: Annotated[str, Form(description="Claim form as a JSON string (official claims.json entry)")],
                 idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
                 attachments: Annotated[list[UploadFile] | None, File()] = None,
                 c: Container = Depends(container), rl: RateLimiter = Depends(limiter)):
    rl.hit(f"submit:{user.user_id}")
    if not IDEM.fullmatch(idempotency_key):
        raise Invalid("Idempotency-Key must be 8-80 chars of [A-Za-z0-9._:-]", code="invalid_idempotency_key")
    files = []
    for f in attachments or []:
        files.append((f.filename or "upload", await f.read()))
    res = intake.submit_claim(db, c.store, c.settings, user, idempotency_key, claim.encode("utf-8"), files)
    if res.replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    status = db.get(Claim, res.claim_id).status
    return S.ClaimAccepted(claim_id=res.claim_id, submission_id=res.submission_id, job_id=res.job_id,
                           status=status, replayed=res.replayed)


@router.get("/claims", response_model=list[S.ClaimSummary], tags=["claims"], responses=ERRORS,
            summary="List claims visible to the caller")
def list_claims(db: DB, user: Me, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    q = select(Claim)
    if user.role not in ("admin", "auditor"):
        queues = review.queues_for(user)
        visible = Claim.owner_user_id == user.user_id
        if queues:
            visible = visible | Claim.claim_id.in_(select(ReviewTask.claim_id).where(ReviewTask.queue.in_(queues)))
        q = q.where(visible)
    rows = db.scalars(q.order_by(Claim.created_at.desc()).limit(limit))
    return [S.ClaimSummary.model_validate(r, from_attributes=True) for r in rows]


@router.get("/claims/{claim_id}", response_model=S.ClaimDetail, tags=["claims"], responses=ERRORS)
def get_claim(claim_id: str, db: DB, user: Me):
    claim = claim_access(db, user, claim_id)
    out = S.ClaimDetail.model_validate(claim, from_attributes=True)
    if user.role in STAFF:
        jobs = db.scalars(select(ProcessingJob).where(ProcessingJob.claim_id == claim_id)
                          .order_by(ProcessingJob.created_at))
        out.jobs = [S.JobInfo.model_validate(j, from_attributes=True) for j in jobs]
    return out


@router.get("/claims/{claim_id}/decision", response_model=S.DecisionView, tags=["claims"], responses=ERRORS,
            summary="Effective decision (human decision if one exists, else the automated one)")
def get_decision(claim_id: str, db: DB, user: Me):
    claim = claim_access(db, user, claim_id)
    h = review.history(db, claim_id)
    eff = h["effective"]
    if eff is None:
        return S.DecisionView(claim_id=claim_id, claim_status=claim.status, source="none", decision=None,
                              needs_human_review=False, eligible_amount_eur=None,
                              explanation="Processing has not produced a decision yet.")
    auto = h["automated_decisions"][-1] if h["automated_decisions"] else None
    payload = auto.payload if auto else {}
    open_review = eff["source"] == "automated" and auto is not None and auto.route in ("human_review", "fraud_review")
    # Both internal review queues look the same to a claimant.
    public_route = "human_review" if open_review else eff.get("route")
    view = S.DecisionView(
        claim_id=claim_id, claim_status=claim.status, source=eff["source"], decision=eff["decision"],
        route=None if eff["source"] == "human_review" else public_route, needs_human_review=open_review,
        eligible_amount_eur=eff["eligible_amount_eur"],
        explanation=("A reviewer has decided this claim." if eff["source"] == "human_review"
                     else ("Your claim is being reviewed by a specialist." if open_review
                           else "An automated assessment is available.")))
    if user.role in STAFF:
        view.route = eff.get("route") or (auto.route if auto else None)
        view.explanation = payload.get("explanation") if eff["source"] == "automated" else view.explanation
        view.fraud_risk, view.fraud_score = payload.get("fraud_risk"), payload.get("fraud_score")
        view.clause_citations, view.evidence_citations = payload.get("clause_citations"), payload.get("evidence_citations")
        view.validator_status, view.automated = payload.get("validator_status"), payload
    return view


@router.get("/claims/{claim_id}/history", response_model=S.HistoryOut, tags=["claims"], responses=ERRORS,
            summary="Every automated decision and reviewer action (staff only); nothing is overwritten")
def get_history(claim_id: str, db: DB, user: Me):
    claim_access(db, user, claim_id)
    if user.role not in STAFF:
        raise NotFound("claim not found")
    h = review.history(db, claim_id)
    return S.HistoryOut(
        claim_id=claim_id, effective=h["effective"],
        automated_decisions=[S.AutomatedDecisionOut(
            decision_id=a.decision_id, run_id=a.run_id, status=a.status, disposition=a.disposition, route=a.route,
            fraud_risk=a.fraud_risk, eligible_amount_eur=_money(a.eligible_amount_eur),
            validator_status=a.validator_status, snapshot_id=a.snapshot_id, created_at=a.created_at)
            for a in h["automated_decisions"]],
        review_actions=[S.ReviewActionOut(
            action_id=r.action_id, task_id=r.task_id, decision_id=r.decision_id, actor_user_id=r.actor_user_id,
            action=r.action, final_disposition=r.final_disposition, eligible_amount_eur=_money(r.eligible_amount_eur),
            reason=r.reason, cited_evidence_ids=r.cited_evidence_ids, cited_clause_ids=r.cited_clause_ids,
            task_version=r.task_version, created_at=r.created_at) for r in h["review_actions"]])


@router.get("/claims/{claim_id}/evidence", response_model=S.EvidenceOut, tags=["claims"], responses=ERRORS,
            summary="Frozen EvidenceStore of the latest run (staff only)")
def get_evidence(claim_id: str, db: DB, user: Me):
    claim_access(db, user, claim_id)
    if user.role not in STAFF:
        raise NotFound("claim not found")
    snap = db.scalar(select(EvidenceSnapshotRow).where(EvidenceSnapshotRow.claim_id == claim_id)
                     .order_by(EvidenceSnapshotRow.created_at.desc()).limit(1))
    if snap is None:
        raise NotFound("no evidence snapshot yet")
    return S.EvidenceOut(claim_id=claim_id, snapshot_id=snap.snapshot_id, sha256=snap.sha256,
                         evidence_store=json.loads(snap.canonical))


@lru_cache(maxsize=1)
def _registry():
    from ..policy.registry import PolicyRegistry
    return PolicyRegistry.load()


@router.get("/claims/{claim_id}/evidence-graph", tags=["claims"], responses=ERRORS,
            summary="Evidence graph of the latest automated decision: decision -> rule -> evidence/clause -> "
                    "source (staff only; built from stored records, never from raw files)")
def get_evidence_graph(claim_id: str, db: DB, user: Me,
                       format: Annotated[str, Query(pattern="^(json|dot|markdown)$")] = "json"):
    from ..reporting.evidence_graph import build_evidence_graph, to_dot, to_markdown
    claim_access(db, user, claim_id)
    if user.role not in STAFF:
        raise NotFound("claim not found")
    dec = db.scalar(select(AutomatedDecision).where(AutomatedDecision.claim_id == claim_id)
                    .order_by(AutomatedDecision.created_at.desc()).limit(1))
    snap = db.get(EvidenceSnapshotRow, dec.snapshot_id) if dec is not None and dec.snapshot_id else None
    if snap is None:
        raise NotFound("no automated decision with a frozen snapshot yet")
    graph = build_evidence_graph(dec.payload, json.loads(snap.canonical), snap.provenance, _registry())
    if format == "dot":
        return Response(to_dot(graph), media_type="text/vnd.graphviz")
    if format == "markdown":
        return Response(to_markdown(graph), media_type="text/markdown; charset=utf-8")
    return graph


@router.get("/claims/{claim_id}/audit", response_model=S.AuditOut, tags=["audit"], responses=ERRORS,
            summary="Audit events of one claim + global chain verification (auditor/admin)")
def get_audit(claim_id: str, db: DB, user: Annotated[User, Depends(require("auditor", "admin"))]):
    claim_access(db, user, claim_id)
    ok, n, bad = audit_store.verify(db)
    events = db.scalars(select(AuditEvent).where(AuditEvent.claim_id == claim_id).order_by(AuditEvent.seq))
    return S.AuditOut(chain_ok=ok, events_checked=n, first_bad_event_id=bad,
                      events=[S.AuditEventOut.model_validate(e, from_attributes=True) for e in events])


@router.get("/audit/verify", response_model=S.AuditVerifyOut, tags=["audit"], responses=ERRORS)
def verify_audit(db: DB, user: Annotated[User, Depends(require("auditor", "admin"))]):
    ok, n, bad = audit_store.verify(db)
    return S.AuditVerifyOut(chain_ok=ok, events_checked=n, first_bad_event_id=bad)


# ---------------------------------------------------------------- review
@router.get("/review/tasks", response_model=list[S.TaskOut], tags=["review"], responses=ERRORS,
            summary="Review queue (reviewers: human_review; investigators: fraud_review)")
def tasks(db: DB, user: Me, queue: Annotated[str | None, Query(pattern="^(human_review|fraud_review)$")] = None,
          status: Annotated[str | None, Query(pattern="^(open|claimed|resolved)$")] = None):
    return [S.TaskOut.model_validate(t, from_attributes=True) for t in review.list_tasks(db, user, queue, status)]


@router.post("/review/tasks/{task_id}/claim", response_model=S.TaskOut, tags=["review"], responses=ERRORS)
def claim_task(task_id: str, body: S.VersionedRequest, db: DB, user: Me):
    return S.TaskOut.model_validate(review.claim_task(db, user, task_id, body.expected_version), from_attributes=True)


@router.post("/review/tasks/{task_id}/release", response_model=S.TaskOut, tags=["review"], responses=ERRORS)
def release_task(task_id: str, body: S.ReleaseRequest, db: DB, user: Me):
    t = review.release_task(db, user, task_id, body.expected_version, body.reason)
    return S.TaskOut.model_validate(t, from_attributes=True)


@router.post("/review/tasks/{task_id}/decision", response_model=S.ReviewActionOut, tags=["review"],
             responses=ERRORS, summary="Record a reviewer decision (new row; the automated decision is untouched)")
def decide(task_id: str, body: S.ReviewDecisionRequest, db: DB, user: Me):
    if user.role not in ("reviewer", "investigator", "admin"):
        raise Forbidden("your role cannot decide review tasks")
    r = review.decide(db, user, task_id, expected_version=body.expected_version, action=body.action,
                      reason=body.reason, final_disposition=body.final_disposition,
                      eligible_amount=body.eligible_amount, evidence_ids=body.cited_evidence_ids,
                      clause_ids=body.cited_clause_ids)
    return S.ReviewActionOut(action_id=r.action_id, task_id=r.task_id, decision_id=r.decision_id,
                             actor_user_id=r.actor_user_id, action=r.action, final_disposition=r.final_disposition,
                             eligible_amount_eur=_money(r.eligible_amount_eur), reason=r.reason,
                             cited_evidence_ids=r.cited_evidence_ids, cited_clause_ids=r.cited_clause_ids,
                             task_version=r.task_version, created_at=r.created_at)

