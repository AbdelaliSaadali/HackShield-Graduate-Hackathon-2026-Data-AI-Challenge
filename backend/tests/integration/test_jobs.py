"""Durable jobs: bounded retries, safe dead-letter, crash recovery, fencing, concurrency (CT-023, CT-024)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.services.jobs import LeaseLost, lease_next, persist_result
from app.storage.models import AutomatedDecision, Claim, ProcessingJob, ReviewTask, Run

from .helpers import estimate, generated, submit


class Flaky:
    """Pipeline stand-in that fails `fail_times` times with a technical error, then delegates."""

    def __init__(self, real, fail_times):
        self.real, self.left, self.calls = real, fail_times, 0

    def process_submission(self, sub, store_raw=True):
        self.calls += 1
        if self.left > 0:
            self.left -= 1
            raise RuntimeError("transient backend failure")
        return self.real.process_submission(sub, store_raw=store_raw)


def _job(env, claim_id):
    with env.database.session() as s:
        return s.scalar(select(ProcessingJob).where(ProcessingJob.claim_id == claim_id))


def test_transient_failure_is_retried_then_succeeds(env):
    assert submit(env, "alice", generated("CLM-RETRY-1"), files=[estimate()]).status_code == 202
    w = env.worker()
    w.pipeline = Flaky(env.pipeline, fail_times=2)
    assert w.drain() == ["retry_wait", "retry_wait", "succeeded"]
    job = _job(env, "CLM-RETRY-1")
    assert (job.status, job.attempts) == ("succeeded", 3)
    with env.database.session() as s:
        runs = s.scalars(select(Run).where(Run.claim_id == "CLM-RETRY-1").order_by(Run.attempt)).all()
        assert [r.status for r in runs] == ["failed", "failed", "completed"]
        assert s.get(Claim, "CLM-RETRY-1").status == "completed"


def test_exhausted_retries_fail_safely_to_human_review(env):
    assert submit(env, "alice", generated("CLM-DEAD-1"), files=[estimate()]).status_code == 202
    w = env.worker()
    w.pipeline = Flaky(env.pipeline, fail_times=99)
    assert w.drain() == ["retry_wait", "retry_wait", "dead"]
    assert w.pipeline.calls == 3  # bounded: max_attempts
    with env.database.session() as s:
        dec = s.scalar(select(AutomatedDecision).where(AutomatedDecision.claim_id == "CLM-DEAD-1"))
        assert (dec.status, dec.disposition, dec.route, dec.eligible_amount_eur) == (
            "technical_failure", "undetermined", "human_review", None)
        task = s.scalar(select(ReviewTask).where(ReviewTask.claim_id == "CLM-DEAD-1"))
        assert task.queue == "human_review" and "TECHNICAL_FAILURE" in task.reason_codes
        assert s.get(Claim, "CLM-DEAD-1").status == "needs_human_review"
    d = env.client.get("/claims/CLM-DEAD-1/decision", headers=env.h("aude")).json()
    assert d["decision"] == "undetermined" and "not a coverage decision" in d["explanation"]


def test_crashed_worker_lease_expires_and_job_is_recovered(env):
    assert submit(env, "alice", generated("CLM-CRASH-1"), files=[estimate()]).status_code == 202
    with env.database.session() as s:
        dead_lease = lease_next(s, env.settings, "w-crashed")  # leased, then the worker "dies"
    assert env.worker().drain() == []  # lease still valid: nobody steals it
    with env.database.session() as s:
        s.execute(update(ProcessingJob).values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        s.commit()
    assert env.worker("w-rescuer").drain() == ["succeeded"]
    job = _job(env, "CLM-CRASH-1")
    assert (job.status, job.attempts) == ("succeeded", 2)
    # The crashed worker comes back and tries to publish: fenced out.
    res = env.pipeline.process(b"{}", [])
    with env.database.session() as s, pytest.raises(LeaseLost):
        persist_result(s, dead_lease, res)
    with env.database.session() as s:
        assert s.scalar(select(func.count()).select_from(AutomatedDecision)) == 1


def test_crash_on_last_attempt_ends_dead_not_stuck(env):
    assert submit(env, "alice", generated("CLM-CRASH-2"), files=[estimate()]).status_code == 202
    with env.database.session() as s:
        s.execute(update(ProcessingJob).values(status="running", attempts=3, lease_owner="w-gone",
                                               lease_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        s.execute(update(Run).values(status="running"))
        s.add(Run(run_id="run-crashed-last", job_id=_job(env, "CLM-CRASH-2").job_id, claim_id="CLM-CRASH-2",
                  attempt=3, status="running", pipeline_version="test"))
        s.commit()
    assert env.worker().drain() == []
    job = _job(env, "CLM-CRASH-2")
    assert (job.status, job.last_error_code) == ("dead", "job_timeout")


def test_tampered_artifact_is_never_processed(env):
    assert submit(env, "alice", generated("CLM-TAMPER-1"), files=[estimate()]).status_code == 202
    for p in (env.settings.object_store_root / "CLM-TAMPER-1").iterdir():
        p.chmod(0o600)
        p.write_bytes(p.read_bytes().replace(b"1200", b"9200"))
    assert env.worker().drain() == ["retry_wait", "retry_wait", "dead"]
    assert _job(env, "CLM-TAMPER-1").last_error_code == "artifact_integrity"
    with env.database.session() as s:
        assert s.scalar(select(func.count()).select_from(Run).where(Run.status == "completed")) == 0


def test_concurrent_workers_process_each_job_exactly_once(env):
    for i in range(4):
        assert submit(env, "alice", generated(f"CLM-PAR-{i}"), files=[estimate()]).status_code == 202
    done: list[str] = []
    workers = [env.worker(f"w-{i}") for i in range(3)]
    threads = [threading.Thread(target=lambda w=w: done.extend(w.drain())) for w in workers]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(done) == ["succeeded"] * 4
    with env.database.session() as s:
        assert s.scalar(select(func.count()).select_from(Run)) == 4
        assert s.scalar(select(func.count()).select_from(AutomatedDecision)) == 4
