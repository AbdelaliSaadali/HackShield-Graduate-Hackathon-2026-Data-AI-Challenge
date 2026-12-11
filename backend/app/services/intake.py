"""Idempotent claim intake (architecture 12.2, CT-016).

One transaction creates the claim, the submission, artifact rows and a queued job, plus audit events.
Raw bytes go to the private object store under server-generated keys.

Idempotency: (submitted_by, Idempotency-Key) is unique. Replaying the same key with the same request
returns the original result; the same key with a different request is a 409. Two concurrent first
requests race on the unique constraint; the loser re-reads the winner's row.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..domain.errors import IntakeRejected
from ..extractors.form import parse_form
from ..intake.validate import validate_submission
from ..settings import Settings
from ..storage import audit
from ..storage.models import ArtifactRow, Claim, ProcessingJob, Submission, User
from ..storage.objects import ObjectStore
from .errors import Conflict, Invalid

PENDING_RUN = "run-pending"


@dataclass(frozen=True)
class IntakeResult:
    claim_id: str
    submission_id: str
    job_id: str
    replayed: bool


def request_fingerprint(form: bytes, attachments: list[tuple[str, bytes]]) -> str:
    h = hashlib.sha256(b"form\0" + hashlib.sha256(form).digest())
    for name, data in attachments:
        h.update(b"file\0" + name.encode()[:120] + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


def _existing(db: Session, user: User, key: str, fingerprint: str) -> IntakeResult | None:
    sub = db.scalar(select(Submission).where(Submission.submitted_by == user.user_id,
                                             Submission.idempotency_key == key))
    if sub is None:
        return None
    if sub.request_sha256 != fingerprint:
        raise Conflict("Idempotency-Key was already used with a different request", code="idempotency_key_reused")
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.submission_id == sub.submission_id)
                    .order_by(ProcessingJob.created_at))
    return IntakeResult(sub.claim_id, sub.submission_id, job.job_id, replayed=True)


def submit_claim(db: Session, store: ObjectStore, settings: Settings, user: User, idempotency_key: str,
                 form: bytes, attachments: list[tuple[str, bytes]]) -> IntakeResult:
    fingerprint = request_fingerprint(form, attachments)
    if (found := _existing(db, user, idempotency_key, fingerprint)) is not None:
        return found
    try:
        claim_id = parse_form(form).claim_id
        sub = validate_submission(claim_id, PENDING_RUN, form, attachments)
    except IntakeRejected as exc:
        raise Invalid("; ".join(exc.reasons)) from exc
    except ValueError as exc:
        raise Invalid(str(exc).splitlines()[0][:200]) from exc

    if db.get(Claim, claim_id) is not None:
        # An identical request (same user, key and body) may have committed after our first lookup:
        # re-check the key so it is answered as a replay, not as a conflict.
        if (found := _existing(db, user, idempotency_key, fingerprint)) is not None:
            return found
        # Same answer whether the claim belongs to this user or another: no existence oracle.
        raise Conflict("claim_id is not available for a new submission", code="claim_id_unavailable")

    submission_id = f"sub-{uuid.uuid4().hex[:20]}"
    job_id = f"job-{uuid.uuid4().hex[:20]}"
    form_decl = parse_form(form)
    try:
        db.add(Claim(claim_id=claim_id, owner_user_id=user.user_id, policy_id_declared=form_decl.policy_id,
                     status="received"))
        db.flush()
        db.add(Submission(submission_id=submission_id, claim_id=claim_id, submitted_by=user.user_id,
                          idempotency_key=idempotency_key, request_sha256=fingerprint))
        db.flush()
        for art in sub.manifest.artifacts:
            key = ObjectStore.key_for(claim_id, art.artifact_id)
            db.add(ArtifactRow(artifact_id=art.artifact_id, claim_id=claim_id, submission_id=submission_id,
                               role=art.role, media_type=art.media_type, sha256=art.sha256,
                               byte_count=art.byte_count, storage_key=key, declared_name=art.declared_name))
        db.add(ProcessingJob(job_id=job_id, claim_id=claim_id, submission_id=submission_id, status="queued",
                             max_attempts=settings.max_job_attempts))
        db.flush()
    except IntegrityError:
        db.rollback()
        if (found := _existing(db, user, idempotency_key, fingerprint)) is not None:
            return found  # lost a concurrent race with an identical request
        raise Conflict("claim_id is not available for a new submission", code="claim_id_unavailable") from None

    # Bytes are written only after the rows exist in this transaction; if the commit fails the
    # orphaned objects are unreachable (no row references them) and are swept by retention.
    for art in sub.manifest.artifacts:
        store.put(ObjectStore.key_for(claim_id, art.artifact_id), sub.contents[art.artifact_id])
    audit.append(db, actor=f"user:{user.user_id}", stage="intake", action="claim_submitted", status="accepted",
                 claim_id=claim_id, payload={"submission_id": submission_id, "job_id": job_id,
                                             "artifacts": [{"artifact_id": a.artifact_id, "role": a.role,
                                                            "sha256": a.sha256} for a in sub.manifest.artifacts]})
    audit.append(db, actor="system:intake", stage="jobs", action="job_queued", status="queued", claim_id=claim_id,
                 payload={"job_id": job_id, "max_attempts": settings.max_job_attempts})
    db.commit()
    return IntakeResult(claim_id, submission_id, job_id, replayed=False)
