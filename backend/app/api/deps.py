"""Request dependencies: DB session, authenticated user, role checks and the single claim-access rule.

Claim access (checked on EVERY claim endpoint through `claim_access`):
- admin, auditor:            any claim
- submitter:                 only claims they own
- reviewer / investigator:   claims with a review task in a queue their role serves (plus their own)
Anything else is answered with 404, so callers cannot probe which claim IDs exist.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Iterator
from dataclasses import dataclass
from threading import Lock

from fastapi import Depends, Request
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from ..services import accounts
from ..services.errors import Forbidden, NotFound, ServiceError
from ..services.review import queues_for
from ..settings import Settings
from ..storage.db import Database
from ..storage.models import Claim, ReviewTask, User
from ..storage.objects import ObjectStore

STAFF = {"reviewer", "investigator", "auditor", "admin"}


class Unauthenticated(ServiceError):
    status, code = 401, "authentication_required"


class RateLimited(ServiceError):
    status, code = 429, "rate_limited"


@dataclass
class Container:
    settings: Settings
    database: Database
    store: ObjectStore


def container(request: Request) -> Container:
    return request.app.state.container


def session(c: Container = Depends(container)) -> Iterator[Session]:
    with c.database.session() as s:
        yield s


def bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise Unauthenticated("missing bearer token")
    return token.strip()


def current_user(request: Request, db: Session = Depends(session)) -> User:
    user = accounts.resolve_token(db, bearer(request))
    if user is None:
        raise Unauthenticated("invalid or expired token")
    request.state.user_id = user.user_id
    return user


def require(*roles: str):
    def check(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise Forbidden("your role cannot perform this action")
        return user

    return check


def claim_access(db: Session, user: User, claim_id: str) -> Claim:
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise NotFound("claim not found")
    if user.role in ("admin", "auditor") or claim.owner_user_id == user.user_id:
        return claim
    queues = queues_for(user)
    if queues and db.scalar(select(exists().where(ReviewTask.claim_id == claim_id, ReviewTask.queue.in_(queues)))):
        return claim
    raise NotFound("claim not found")


class RateLimiter:
    """Sliding one-minute window per key (in-process; a shared store is needed for multiple replicas)."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = Lock()

    def hit(self, key: str, limit: int | None = None) -> None:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= (limit or self.per_minute):
                raise RateLimited("too many requests; slow down")
            q.append(now)


def limiter(request: Request) -> RateLimiter:
    return request.app.state.limiter
