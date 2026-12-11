# Password hashing, dummy-hash timing equalisation, lockout and digest-only session storage adapted
#   from ilyas-allali/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge @ cd92011a :
#   backend/claimshield/portal/auth.py, used with the author's permission.
# Upgrades: opaque bearer tokens for an API client (no cookies, so no CSRF surface), versioned hash
#   format, configurable lockout, constant-time comparison everywhere, explicit token revocation.
"""Credential primitives. Nothing here logs or returns a secret."""

from __future__ import annotations

import hashlib
import hmac
import secrets

_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}
_PREFIX = "scrypt-v1"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return f"{_PREFIX}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        prefix, salt_hex, dk_hex = stored.split("$")
    except ValueError:
        return False
    if prefix != _PREFIX:
        return False
    dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), dklen=32, **_SCRYPT)
    return hmac.compare_digest(dk.hex(), dk_hex)


# Verified against when the username does not exist, so both paths cost one scrypt.
DUMMY_HASH = hash_password(secrets.token_urlsafe(24))


def new_token() -> tuple[str, str]:
    """(token shown once to the client, digest stored in the database)."""
    token = secrets.token_urlsafe(32)
    return token, token_digest(token)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


MIN_PASSWORD_LENGTH = 12


def password_problem(password: str) -> str | None:
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"password must be at least {MIN_PASSWORD_LENGTH} characters"
    if len(password) > 256:
        return "password is too long"
    return None
