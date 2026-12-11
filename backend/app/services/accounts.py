"""Users, login with lockout, and bearer-token issue / resolve / revoke."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth.security import (
    DUMMY_HASH,
    hash_password,
    new_token,
    password_problem,
    token_digest,
    verify_password,
)
from ..settings import Settings
from ..storage import audit
from ..storage.models import ROLES, ApiToken, User
from .errors import Conflict, Invalid, ServiceError

USERNAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,47}$")


class AuthFailed(ServiceError):
    status, code = 401, "invalid_credentials"


class Locked(ServiceError):
    status, code = 429, "account_locked"


def create_user(db: Session, username: str, password: str, role: str, actor: str = "system:bootstrap") -> User:
    username = username.strip().lower()
    if not USERNAME.fullmatch(username):
        raise Invalid("username must be 3-48 chars of a-z, 0-9, '.', '_' or '-'")
    if role not in ROLES:
        raise Invalid(f"role must be one of {ROLES}")
    if (problem := password_problem(password)) is not None:
        raise Invalid(problem)
    if db.scalar(select(User).where(User.username == username)) is not None:
        raise Conflict("username already exists", code="username_taken")
    user = User(user_id=f"usr-{uuid.uuid4().hex[:16]}", username=username, role=role,
                password_hash=hash_password(password))
    db.add(user)
    db.flush()
    audit.append(db, actor=actor, stage="accounts", action="user_created", status="ok",
                 payload={"user_id": user.user_id, "role": role})
    db.commit()
    return user


def login(db: Session, settings: Settings, username: str, password: str) -> tuple[str, datetime, User]:
    now = datetime.now(UTC)
    user = db.scalar(select(User).where(User.username == username.strip().lower()).with_for_update())
    if user is not None and user.locked_until is not None and user.locked_until > now:
        db.rollback()
        raise Locked("too many failed attempts; try again later")
    ok = verify_password(password, user.password_hash if user else DUMMY_HASH)
    if not ok or user is None or not user.active:
        if user is not None:
            user.failed_logins += 1
            if user.failed_logins >= settings.login_max_failures:
                user.failed_logins = 0
                user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
                audit.append(db, actor="system:auth", stage="auth", action="account_locked", status="locked",
                             payload={"user_id": user.user_id})
        audit.append(db, actor="system:auth", stage="auth", action="login_failed", status="denied",
                     payload={"user_id": user.user_id if user else None})
        db.commit()
        raise AuthFailed("invalid username or password")
    user.failed_logins, user.locked_until = 0, None
    token, digest = new_token()
    expires = now + timedelta(minutes=settings.token_ttl_minutes)
    db.add(ApiToken(token_digest=digest, user_id=user.user_id, expires_at=expires))
    audit.append(db, actor=f"user:{user.user_id}", stage="auth", action="login", status="ok",
                 payload={"token_digest_prefix": digest[:8], "expires_at": expires.isoformat()})
    db.commit()
    return token, expires, user


def resolve_token(db: Session, token: str) -> User | None:
    if not token or len(token) > 200:
        return None
    row = db.get(ApiToken, token_digest(token))
    now = datetime.now(UTC)
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        return None
    user = db.get(User, row.user_id)
    return user if user is not None and user.active else None


def revoke_token(db: Session, token: str, user: User) -> None:
    row = db.get(ApiToken, token_digest(token), with_for_update=True)
    if row is not None and row.user_id == user.user_id and row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        audit.append(db, actor=f"user:{user.user_id}", stage="auth", action="logout", status="ok", payload={})
    db.commit()
