"""Append-only, hash-chained audit events (architecture section 12.5).

Tamper-EVIDENT, not tamper-proof: anyone able to rewrite the whole chain can forge it. Events
carry codes, IDs and digests only; never raw claim text, document content or secrets.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

GENESIS = "0" * 64


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class AuditTrail:
    def __init__(self, claim_id: str, run_id: str):
        self.claim_id, self.run_id = claim_id, run_id
        self.events: list[dict[str, Any]] = []

    def record(self, stage: str, action: str, status: str, actor: str = "system:pipeline",
               payload: dict[str, Any] | None = None, duration_ms: float | None = None) -> dict[str, Any]:
        prev = self.events[-1]["event_hash"] if self.events else GENESIS
        body = {
            "seq": len(self.events) + 1, "occurred_at": datetime.now(UTC).isoformat(), "claim_id": self.claim_id,
            "run_id": self.run_id, "actor": actor, "stage": stage, "action": action, "status": status,
            "duration_ms": duration_ms, "payload": payload or {}, "payload_digest": _digest(payload or {}),
            "prev_hash": prev,
        }
        body["event_hash"] = _digest(body)
        self.events.append(body)
        return body


def verify_chain(events: list[dict[str, Any]]) -> bool:
    prev = GENESIS
    for i, e in enumerate(events, start=1):
        body = {k: v for k, v in e.items() if k != "event_hash"}
        if e.get("seq") != i or e.get("prev_hash") != prev or _digest(body) != e.get("event_hash"):
            return False
        if _digest(e.get("payload", {})) != e.get("payload_digest"):
            return False
        prev = e["event_hash"]
    return True
