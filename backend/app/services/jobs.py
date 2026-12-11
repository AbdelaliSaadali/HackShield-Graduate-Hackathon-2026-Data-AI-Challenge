"""Durable job processing (architecture 12.3; CT-017, CT-023, CT-024).

Lease: `SELECT ... FOR UPDATE SKIP LOCKED` picks one ready job; a lease owner + expiry is written and
committed before work starts. A crashed worker's job becomes leasable again when the lease expires.
Heartbeat: a background thread extends the lease while the pipeline runs.
Fencing: results are persisted only if the job is still leased by this worker with the same version,
so a worker that lost its lease can never publish.
Retries: technical exceptions are retried with backoff up to `max_attempts`; then the job is `dead`
and the claim gets an explicit technical-failure record and a human review task. A technical failure
is never turned into a coverage outcome.
"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from .. import PIPELINE_VERSION
from ..domain.artifacts import Artifact, ArtifactManifest
from ..intake.validate import Submission as ValidatedSubmission
from ..orchestration.pipeline import Pipeline, RunResult
from ..settings import Settings
from ..storage import audit
from ..storage.db import Database
from ..storage.models import (
    ArtifactRow,
    AutomatedDecision,
    Claim,
    EvidenceSnapshotRow,
    ProcessingJob,
    ReviewTask,
    Run,
)
from ..storage.objects import ObjectStore


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Lease:
    job_id: str
    claim_id: str
    submission_id: str
    run_id: str
    attempt: int
    version: int
    worker_id: str


class LeaseLost(RuntimeError):
    pass


def lease_next(db: Session, settings: Settings, worker_id: str) -> Lease | None:
    now = _now()
    job = db.scalar(
        select(ProcessingJob)
        .where(or_(
            ProcessingJob.status.in_(("queued", "retry_wait")) & (ProcessingJob.available_at <= now),
            (ProcessingJob.status == "running") & (ProcessingJob.lease_expires_at < now),
        ))
        .order_by(ProcessingJob.available_at)
        .with_for_update(skip_locked=True)
        .limit(1))
    if job is None:
        db.rollback()
        return None
    if job.status == "running":  # previous worker died mid-run
        audit.append(db, actor=f"worker:{worker_id}", stage="jobs", action="lease_expired_recovered",
                     status="recovered", claim_id=job.claim_id,
                     payload={"job_id": job.job_id, "previous_owner": job.lease_owner, "attempts": job.attempts})
        if job.attempts >= job.max_attempts:
            _mark_dead(db, job, "job_timeout", worker_id)
            db.commit()
            return None
    job.status = "running"
    job.attempts += 1
    job.lease_owner = worker_id
    job.lease_expires_at = now + timedelta(seconds=settings.job_lease_seconds)
    job.version += 1
    job.updated_at = now
    run_id = f"run-{uuid.uuid4()}"
    db.add(Run(run_id=run_id, job_id=job.job_id, claim_id=job.claim_id, attempt=job.attempts, status="running",
               pipeline_version=PIPELINE_VERSION))
    claim = db.get(Claim, job.claim_id, with_for_update=True)
    claim.status, claim.version, claim.updated_at = "processing", claim.version + 1, now
    audit.append(db, actor=f"worker:{worker_id}", stage="jobs", action="job_leased", status="running",
                 claim_id=job.claim_id, run_id=run_id, payload={"job_id": job.job_id, "attempt": job.attempts})
    db.commit()
    return Lease(job.job_id, job.claim_id, job.submission_id, run_id, job.attempts, job.version, worker_id)


def _fenced_job(db: Session, lease: Lease) -> ProcessingJob:
    job = db.get(ProcessingJob, lease.job_id, with_for_update=True)
    if job is None or job.status != "running" or job.lease_owner != lease.worker_id or job.version != lease.version:
        raise LeaseLost(f"job {lease.job_id} is no longer leased by {lease.worker_id}")
    return job


def heartbeat(db: Session, settings: Settings, lease: Lease) -> bool:
    res = db.execute(update(ProcessingJob)
                     .where(ProcessingJob.job_id == lease.job_id, ProcessingJob.lease_owner == lease.worker_id,
                            ProcessingJob.version == lease.version, ProcessingJob.status == "running")
                     .values(lease_expires_at=_now() + timedelta(seconds=settings.job_lease_seconds)))
    db.commit()
    return res.rowcount == 1


def load_submission(db: Session, store: ObjectStore, lease: Lease) -> ValidatedSubmission:
    rows = db.scalars(select(ArtifactRow).where(ArtifactRow.submission_id == lease.submission_id)
                      .order_by(ArtifactRow.created_at, ArtifactRow.artifact_id)).all()
    db.rollback()
    arts, contents = [], {}
    for r in rows:
        contents[r.artifact_id] = store.get(r.storage_key, r.sha256)  # hash-verified read
        arts.append(Artifact(artifact_id=r.artifact_id, claim_id=r.claim_id, run_id=lease.run_id, role=r.role,
                             media_type=r.media_type, sha256=r.sha256, byte_count=r.byte_count,
                             declared_name=r.declared_name))
    # claim_form first, as produced at intake
    arts.sort(key=lambda a: a.role != "claim_form")
    return ValidatedSubmission(ArtifactManifest(claim_id=lease.claim_id, run_id=lease.run_id, artifacts=arts),
                               contents)


def _jsonable(obj: Any) -> Any:
    return json.loads(json.dumps(obj, default=lambda o: str(o) if isinstance(o, Decimal) else str(o)))


def persist_result(db: Session, lease: Lease, res: RunResult) -> str:
    """Publish one run atomically. Returns the decision_id."""
    job = _fenced_job(db, lease)
    now = _now()
    d = res.decision or {}
    snapshot_id = None
    if res.snapshot is not None:
        snap = res.snapshot
        snapshot_id = snap.snapshot_id
        db.add(EvidenceSnapshotRow(snapshot_id=snap.snapshot_id, run_id=lease.run_id, claim_id=lease.claim_id,
                                   schema_version=snap.schema_version, sha256=snap.sha256, canonical=snap.canonical,
                                   provenance=res.sidecar.model_dump(mode="json"), frozen_at=snap.frozen_at))
        db.flush()
    amount = d.get("eligible_amount_eur_text")
    decision_id = f"dec-{uuid.uuid4().hex[:20]}"
    db.add(AutomatedDecision(
        decision_id=decision_id, run_id=lease.run_id, claim_id=lease.claim_id, snapshot_id=snapshot_id,
        status=d.get("status", res.status), disposition=d.get("decision"), route=d.get("route"),
        fraud_risk=d.get("fraud_risk"), eligible_amount_eur=Decimal(amount) if amount else None,
        validator_status=d.get("validator_status", "not_run"), payload=_jsonable(d)))
    db.flush()
    route = d.get("route")
    if route in ("human_review", "fraud_review"):
        db.add(ReviewTask(task_id=f"task-{uuid.uuid4().hex[:20]}", claim_id=lease.claim_id, decision_id=decision_id,
                          queue=route, status="open", reason_codes=list(d.get("reason_codes", []))))
    run = db.get(Run, lease.run_id)
    run.status, run.finished_at = res.status, now
    run.stages, run.errors = _jsonable(res.stages), _jsonable([e.model_dump() for e in res.errors])
    job.status, job.lease_owner, job.lease_expires_at = "succeeded", None, None
    job.version, job.updated_at = job.version + 1, now
    claim = db.get(Claim, lease.claim_id, with_for_update=True)
    claim.status = {"completed": "completed", "invalid_input": "invalid_input"}.get(res.status, "needs_human_review")
    claim.version, claim.updated_at = claim.version + 1, now
    for st in res.stages:  # mirror the run's in-memory stage trail into the persistent chain
        audit.append(db, actor="system:pipeline", stage=st["stage"], action="stage_completed", status=st["status"],
                     claim_id=lease.claim_id, run_id=lease.run_id,
                     payload=_jsonable({k: v for k, v in st.items() if k not in ("stage", "status")}))
    audit.append(db, actor="system:pipeline", stage="publish", action="automated_decision_recorded",
                 status=d.get("status", res.status), claim_id=lease.claim_id, run_id=lease.run_id,
                 payload={"decision_id": decision_id, "disposition": d.get("decision"), "route": route,
                          "fraud_risk": d.get("fraud_risk"), "validator_status": d.get("validator_status"),
                          "snapshot_sha256": res.snapshot.sha256 if res.snapshot else None,
                          "eligible_amount_eur": amount})
    db.commit()
    return decision_id


def _mark_dead(db: Session, job: ProcessingJob, code: str, worker_id: str) -> None:
    """Exhausted retries: explicit technical-failure record + human review task. Never a coverage outcome."""
    now = _now()
    job.status, job.lease_owner, job.lease_expires_at, job.last_error_code = "dead", None, None, code
    job.version, job.updated_at = job.version + 1, now
    run = db.scalar(select(Run).where(Run.job_id == job.job_id).order_by(Run.attempt.desc()).limit(1))
    decision_id = f"dec-{uuid.uuid4().hex[:20]}"
    payload = {"claim_id": job.claim_id, "status": "technical_failure", "decision": "undetermined",
               "coverage_decision": "undetermined", "route": "human_review", "needs_human_review": True,
               "validator_status": "not_run", "error_code": code, "citations": [],
               "explanation": "Processing failed after bounded retries; routed to human review. "
                              "This is not a coverage decision."}
    db.add(AutomatedDecision(decision_id=decision_id, run_id=run.run_id, claim_id=job.claim_id, snapshot_id=None,
                             status="technical_failure", disposition="undetermined", route="human_review",
                             fraud_risk="unknown", validator_status="not_run", payload=payload))
    db.flush()
    db.add(ReviewTask(task_id=f"task-{uuid.uuid4().hex[:20]}", claim_id=job.claim_id, decision_id=decision_id,
                      queue="human_review", status="open", reason_codes=["TECHNICAL_FAILURE", code.upper()]))
    if run.finished_at is None:
        run.status, run.finished_at = "failed", now
    claim = db.get(Claim, job.claim_id, with_for_update=True)
    claim.status, claim.version, claim.updated_at = "needs_human_review", claim.version + 1, now
    audit.append(db, actor=f"worker:{worker_id}", stage="jobs", action="job_dead", status="dead",
                 claim_id=job.claim_id, run_id=run.run_id,
                 payload={"job_id": job.job_id, "attempts": job.attempts, "error_code": code,
                          "decision_id": decision_id})


def record_failure(db: Session, settings: Settings, lease: Lease, code: str) -> str:
    """Technical exception during a run: retry with backoff, or give up safely. Returns the new status."""
    job = _fenced_job(db, lease)
    now = _now()
    run = db.get(Run, lease.run_id)
    run.status, run.finished_at = "failed", now
    run.errors = [{"stage": "worker", "code": code}]
    if job.attempts >= job.max_attempts:
        _mark_dead(db, job, code, lease.worker_id)
        db.commit()
        return "dead"
    backoff = settings.retry_backoff_seconds[min(job.attempts - 1, len(settings.retry_backoff_seconds) - 1)]
    job.status, job.lease_owner, job.lease_expires_at, job.last_error_code = "retry_wait", None, None, code
    job.available_at, job.version, job.updated_at = now + timedelta(seconds=backoff), job.version + 1, now
    audit.append(db, actor=f"worker:{lease.worker_id}", stage="jobs", action="job_retry_scheduled",
                 status="retry_wait", claim_id=lease.claim_id, run_id=lease.run_id,
                 payload={"job_id": job.job_id, "attempt": job.attempts, "error_code": code, "backoff_s": backoff})
    db.commit()
    return "retry_wait"


def _error_code(exc: BaseException) -> str:
    from ..storage.objects import ObjectIntegrityError

    if isinstance(exc, ObjectIntegrityError):
        return "artifact_integrity"
    if isinstance(exc, TimeoutError):
        return "job_timeout"
    return "internal_error"


class Worker:
    def __init__(self, database: Database, store: ObjectStore, settings: Settings, pipeline: Pipeline,
                 worker_id: str | None = None):
        self.db, self.store, self.settings, self.pipeline = database, store, settings, pipeline
        self.worker_id = worker_id or f"w-{uuid.uuid4().hex[:10]}"

    def run_once(self) -> str | None:
        """Lease and process at most one job. Returns the job's resulting status, or None if idle."""
        with self.db.session() as s:
            lease = lease_next(s, self.settings, self.worker_id)
        if lease is None:
            return None
        stop = threading.Event()
        beat = threading.Thread(target=self._beat, args=(lease, stop), daemon=True)
        beat.start()
        try:
            with self.db.session() as s:
                sub = load_submission(s, self.store, lease)
            res = self.pipeline.process_submission(sub, store_raw=False)
        except Exception as exc:  # noqa: BLE001 - classified, recorded, retried or failed safely
            stop.set()
            beat.join()
            with self.db.session() as s:
                return record_failure(s, self.settings, lease, _error_code(exc))
        stop.set()
        beat.join()
        with self.db.session() as s:
            persist_result(s, lease, res)
        return "succeeded"

    def _beat(self, lease: Lease, stop: threading.Event) -> None:
        interval = max(1.0, self.settings.job_lease_seconds / 3)
        while not stop.wait(interval):
            with self.db.session() as s:
                if not heartbeat(s, self.settings, lease):
                    return

    def drain(self, max_jobs: int = 100) -> list[str]:
        out = []
        for _ in range(max_jobs):
            status = self.run_once()
            if status is None:
                break
            out.append(status)
        return out
