"""Human review (architecture 11, 13; CT-017, CT-018).

- The automated decision is never modified: every reviewer step is a new `review_actions` row
  (the table is append-only at database level).
- Optimistic concurrency: every task mutation must present the task `version` it read; a stale
  version is a 409 `version_conflict`.
- Segregation of duties: a user can never review a claim they own.
- Queues: `human_review` for reviewers; `fraud_review` for investigators. Admins can do both.
- A final human decision must cite evidence that exists in the claim's frozen snapshot; an override
  additionally needs a written reason (>= 20 chars, also enforced by a DB CHECK constraint).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.evidence import OfficialEvidenceStore
from ..storage import audit
from ..storage.models import AutomatedDecision, Claim, EvidenceSnapshotRow, ReviewAction, ReviewTask, User
from .errors import Conflict, Forbidden, Invalid, NotFound

QUEUE_ROLES = {"human_review": {"reviewer", "admin"}, "fraud_review": {"investigator", "admin"}}
FINAL_ACTIONS = ("confirm", "override")


def queues_for(user: User) -> list[str]:
    return [q for q, roles in QUEUE_ROLES.items() if user.role in roles]


def list_tasks(db: Session, user: User, queue: str | None, status: str | None) -> list[ReviewTask]:
    allowed = queues_for(user)
    if not allowed:
        raise Forbidden("role cannot access review queues")
    if queue is not None and queue not in allowed:
        raise Forbidden("role cannot access this queue")
    q = select(ReviewTask).where(ReviewTask.queue.in_([queue] if queue else allowed))
    if status:
        q = q.where(ReviewTask.status == status)
    return list(db.scalars(q.order_by(ReviewTask.created_at)))


def _task_for_update(db: Session, user: User, task_id: str) -> tuple[ReviewTask, Claim]:
    task = db.get(ReviewTask, task_id, with_for_update=True)
    if task is None or task.queue not in queues_for(user):
        raise NotFound("review task not found")  # same answer for "missing" and "not your queue"
    claim = db.get(Claim, task.claim_id, with_for_update=True)
    if claim.owner_user_id == user.user_id:
        raise Forbidden("segregation of duties: you cannot review your own claim", code="own_claim")
    return task, claim


def _check_version(task: ReviewTask, expected: int) -> None:
    if task.version != expected:
        raise Conflict(f"task version is {task.version}, request was based on {expected}", code="version_conflict")


def _record(db: Session, task: ReviewTask, user: User, action: str, *, reason: str = "",
            final_disposition: str | None = None, amount: Decimal | None = None,
            evidence_ids: list[str] | None = None, clause_ids: list[str] | None = None) -> ReviewAction:
    row = ReviewAction(action_id=f"act-{uuid.uuid4().hex[:20]}", task_id=task.task_id, claim_id=task.claim_id,
                       decision_id=task.decision_id, actor_user_id=user.user_id, action=action, reason=reason,
                       final_disposition=final_disposition, eligible_amount_eur=amount,
                       cited_evidence_ids=evidence_ids or [], cited_clause_ids=clause_ids or [],
                       task_version=task.version)
    db.add(row)
    db.flush()
    return row


def _bump(task: ReviewTask, **changes: Any) -> None:
    for k, v in changes.items():
        setattr(task, k, v)
    task.version += 1
    task.updated_at = datetime.now(UTC)


def claim_task(db: Session, user: User, task_id: str, expected_version: int) -> ReviewTask:
    task, _ = _task_for_update(db, user, task_id)
    _check_version(task, expected_version)
    if task.status != "open":
        raise Conflict(f"task is {task.status}", code="task_not_open")
    _record(db, task, user, "claim")
    _bump(task, status="claimed", assigned_to=user.user_id)
    audit.append(db, actor=f"user:{user.user_id}", stage="review", action="task_claimed", status="claimed",
                 claim_id=task.claim_id, payload={"task_id": task.task_id, "version": task.version})
    db.commit()
    return task


def release_task(db: Session, user: User, task_id: str, expected_version: int, reason: str) -> ReviewTask:
    task, _ = _task_for_update(db, user, task_id)
    _check_version(task, expected_version)
    if task.status != "claimed" or (task.assigned_to != user.user_id and user.role != "admin"):
        raise Conflict("task is not claimed by you", code="task_not_claimed")
    _record(db, task, user, "release", reason=reason)
    _bump(task, status="open", assigned_to=None)
    audit.append(db, actor=f"user:{user.user_id}", stage="review", action="task_released", status="open",
                 claim_id=task.claim_id, payload={"task_id": task.task_id, "version": task.version})
    db.commit()
    return task


def _snapshot_ids(db: Session, decision: AutomatedDecision) -> tuple[set[str], set[str]]:
    if decision.snapshot_id is None:
        return set(), set()
    snap = db.get(EvidenceSnapshotRow, decision.snapshot_id)
    store = OfficialEvidenceStore.model_validate_json(snap.canonical)
    evidence = store.ids()
    clauses = {e.value["clause_id"] for e in store.by_field("contract_clause")}
    return evidence, clauses


def decide(db: Session, user: User, task_id: str, *, expected_version: int, action: str, reason: str,
           final_disposition: str | None, eligible_amount: str | None, evidence_ids: list[str],
           clause_ids: list[str]) -> ReviewAction:
    task, claim = _task_for_update(db, user, task_id)
    _check_version(task, expected_version)
    if task.status != "claimed" or task.assigned_to != user.user_id:
        raise Conflict("claim the task before deciding", code="task_not_claimed")
    decision = db.get(AutomatedDecision, task.decision_id)
    reason = reason.strip()

    if action == "request_information":
        if len(reason) < 10:
            raise Invalid("a request for information needs a reason (>= 10 chars)")
        row = _record(db, task, user, action, reason=reason)
        _bump(task, status="open", assigned_to=None)
        audit.append(db, actor=f"user:{user.user_id}", stage="review", action="information_requested",
                     status="open", claim_id=task.claim_id, payload={"task_id": task.task_id, "action_id": row.action_id})
        db.commit()
        return row
    if action not in FINAL_ACTIONS:
        raise Invalid("unknown review action")

    if action == "confirm":
        if decision.disposition not in ("covered", "not_covered"):
            raise Invalid("only a covered/not_covered recommendation can be confirmed; use override to decide")
        final_disposition = decision.disposition
        amount = decision.eligible_amount_eur
    else:
        if final_disposition not in ("covered", "not_covered", "undetermined"):
            raise Invalid("override needs final_disposition covered, not_covered or undetermined")
        if len(reason) < 20:
            raise Invalid("an override needs a written reason (>= 20 chars)")
        amount = None
        if final_disposition == "covered":
            try:
                amount = Decimal(eligible_amount or "").quantize(Decimal("0.01"))
            except InvalidOperation:
                raise Invalid("a covered override needs eligible_amount (decimal EUR)") from None
            if amount < 0 or amount > Decimal("10000000"):
                raise Invalid("eligible_amount out of range")
        elif eligible_amount not in (None, ""):
            raise Invalid("eligible_amount is only allowed for a covered decision")

    known_ev, known_cl = _snapshot_ids(db, decision)
    if not evidence_ids:
        raise Invalid("a final decision must cite at least one evidence id from the snapshot")
    unknown = sorted(set(evidence_ids) - known_ev) + sorted(set(clause_ids) - known_cl)
    if unknown:
        raise Invalid(f"citations not in this claim's snapshot: {unknown[:5]}", code="citation_invalid")

    row = _record(db, task, user, action, reason=reason, final_disposition=final_disposition, amount=amount,
                  evidence_ids=sorted(set(evidence_ids)), clause_ids=sorted(set(clause_ids)))
    _bump(task, status="resolved")
    claim.status, claim.version, claim.updated_at = "resolved", claim.version + 1, datetime.now(UTC)
    audit.append(db, actor=f"user:{user.user_id}", stage="review", action=f"human_decision_{action}",
                 status="resolved", claim_id=task.claim_id,
                 payload={"task_id": task.task_id, "action_id": row.action_id, "automated_decision_id": decision.decision_id,
                          "automated_disposition": decision.disposition, "final_disposition": final_disposition,
                          "eligible_amount_eur": str(amount) if amount is not None else None})
    db.commit()
    return row


def history(db: Session, claim_id: str) -> dict[str, Any]:
    """Decision history: every automated decision and every reviewer action, oldest first; nothing is
    replaced. The effective decision is the latest final human decision, else the latest automated one."""
    autos = list(db.scalars(select(AutomatedDecision).where(AutomatedDecision.claim_id == claim_id)
                            .order_by(AutomatedDecision.created_at)))
    actions = list(db.scalars(select(ReviewAction).where(ReviewAction.claim_id == claim_id)
                              .order_by(ReviewAction.created_at)))
    finals = [a for a in actions if a.action in FINAL_ACTIONS]
    effective: dict[str, Any] | None = None
    if finals:
        f = finals[-1]
        effective = {"source": "human_review", "action_id": f.action_id, "decision": f.final_disposition,
                     "eligible_amount_eur": str(f.eligible_amount_eur) if f.eligible_amount_eur is not None else None,
                     "decided_by": f.actor_user_id, "automated_decision_id": f.decision_id}
    elif autos:
        a = autos[-1]
        effective = {"source": "automated", "decision_id": a.decision_id, "decision": a.disposition,
                     "route": a.route, "status": a.status,
                     "eligible_amount_eur": str(a.eligible_amount_eur) if a.eligible_amount_eur is not None else None}
    return {"automated_decisions": autos, "review_actions": actions, "effective": effective}
