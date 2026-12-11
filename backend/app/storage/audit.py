"""Persistent hash-chained audit log (architecture 12.5).

One global chain. Appends take a transaction-scoped advisory lock so concurrent writers cannot fork
the chain; the event commits or rolls back together with the business change it describes.
Payloads carry codes, IDs and digests only, never raw claim text, document content or secrets.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .models import AuditEvent

GENESIS = "0" * 64
_LOCK_KEY = 0x5645524943  # arbitrary constant: "VERIC"


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _body(e: AuditEvent) -> dict[str, Any]:
    return {"event_id": e.event_id, "occurred_at": e.occurred_at.astimezone(UTC).isoformat(), "claim_id": e.claim_id,
            "run_id": e.run_id, "actor": e.actor, "stage": e.stage, "action": e.action, "status": e.status,
            "payload_digest": e.payload_digest, "prev_hash": e.prev_hash}


def append(db: Session, *, actor: str, stage: str, action: str, status: str, claim_id: str | None = None,
           run_id: str | None = None, payload: dict[str, Any] | None = None) -> AuditEvent:
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    last = db.scalar(select(AuditEvent.event_hash).order_by(AuditEvent.seq.desc()).limit(1))
    payload = json.loads(json.dumps(payload or {}, default=str))
    ev = AuditEvent(event_id=f"evt-{uuid.uuid4().hex[:20]}", occurred_at=datetime.now(UTC).replace(microsecond=0),
                    claim_id=claim_id, run_id=run_id, actor=actor, stage=stage, action=action, status=status,
                    payload=payload, payload_digest=_digest(payload), prev_hash=last or GENESIS, event_hash="")
    ev.event_hash = _digest(_body(ev))
    db.add(ev)
    db.flush()
    return ev


def verify(db: Session) -> tuple[bool, int, str | None]:
    """Re-walk the whole chain. Returns (ok, events_checked, first_bad_event_id)."""
    prev, n = GENESIS, 0
    for e in db.scalars(select(AuditEvent).order_by(AuditEvent.seq)):
        n += 1
        if e.prev_hash != prev or _digest(e.payload) != e.payload_digest or _digest(_body(e)) != e.event_hash:
            return False, n, e.event_id
        prev = e.event_hash
    return True, n, None
