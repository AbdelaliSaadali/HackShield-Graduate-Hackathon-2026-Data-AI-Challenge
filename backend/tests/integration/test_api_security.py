"""API security: authentication on every route, RBAC matrix, claim ownership (CT-015, CT-018),
credential handling, lockout, rate limits, upload limits, error hygiene, security headers."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text, update

from app.storage.models import ApiToken

from .conftest import PASSWORD
from .helpers import estimate, generated, official, submit, submit_and_process

PUBLIC = {("/health", "get"), ("/ready", "get"), ("/auth/token", "post")}


def _routes(env):
    spec = env.client.app.openapi()
    for path, ops in spec["paths"].items():
        for method in ops:
            yield path.replace("{claim_id}", "CLM-SYN-001").replace("{task_id}", "task-x"), method


def test_every_non_public_route_requires_a_token(env):
    checked = 0
    for path, method in _routes(env):
        if (path, method) in PUBLIC:
            continue
        for headers in ({}, {"Authorization": "Bearer not-a-real-token"}, {"Authorization": "Basic abc"}):
            r = env.client.request(method.upper(), path, headers=headers)
            assert r.status_code == 401, (method, path, r.status_code)
        checked += 1
    assert checked >= 14


def test_expired_and_revoked_tokens_are_rejected(env):
    with env.database.session() as s:
        s.execute(update(ApiToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        s.commit()
    assert env.client.get("/me", headers=env.h("alice")).status_code == 401
    tok = env.client.post("/auth/token", json={"username": "bob", "password": PASSWORD}).json()["access_token"]
    hdr = {"Authorization": f"Bearer {tok}"}
    assert env.client.get("/me", headers=hdr).status_code == 200
    assert env.client.post("/auth/logout", headers=hdr).status_code == 204
    assert env.client.get("/me", headers=hdr).status_code == 401


def test_other_submitter_cannot_see_or_probe_a_claim(env):
    submit_and_process(env, "alice", official("CLM-SYN-001"))
    for sub in ("", "/decision", "/history", "/evidence", "/audit"):
        r_existing = env.client.get(f"/claims/CLM-SYN-001{sub}", headers=env.h("bob"))
        r_missing = env.client.get(f"/claims/CLM-NOPE-9{sub}", headers=env.h("bob"))
        assert r_existing.status_code == r_missing.status_code and r_existing.status_code in (403, 404)
        assert r_existing.json()["error"]["code"] == r_missing.json()["error"]["code"]
    assert env.client.get("/claims", headers=env.h("bob")).json() == []
    assert [c["claim_id"] for c in env.client.get("/claims", headers=env.h("alice")).json()] == ["CLM-SYN-001"]


@pytest.mark.parametrize("user,method,path,expected", [
    ("alice", "get", "/review/tasks", 403),
    ("alice", "post", "/admin/users", 403),
    ("alice", "get", "/audit/verify", 403),
    ("rita", "post", "/admin/users", 403),
    ("rita", "get", "/audit/verify", 403),
    ("aude", "post", "/admin/users", 403),
    ("aude", "get", "/audit/verify", 200),
    ("ivan", "get", "/review/tasks?queue=human_review", 403),
    ("rita", "get", "/review/tasks?queue=human_review", 200),
])
def test_role_matrix(env, user, method, path, expected):
    body = {"username": "mallory", "password": "x" * 20, "role": "admin"} if path == "/admin/users" else None
    r = env.client.request(method.upper(), path, headers=env.h(user), json=body)
    assert r.status_code == expected, r.text


@pytest.mark.parametrize("user", ["rita", "ivan", "aude"])
def test_only_submitters_and_admins_submit(env, user):
    r = submit(env, user, generated("CLM-ROLE-1"), files=[estimate()])
    assert r.status_code == 403


def test_admin_creates_users_and_weak_passwords_rejected(env):
    ok = env.client.post("/admin/users", headers=env.h("adam"),
                         json={"username": "newbie", "password": "long-enough-pass", "role": "reviewer"})
    assert ok.status_code == 201
    weak = env.client.post("/admin/users", headers=env.h("adam"),
                           json={"username": "weakling", "password": "short", "role": "reviewer"})
    assert weak.status_code == 422


def test_secrets_are_stored_hashed(env):
    with env.database.session() as s:
        hashes = [h for (h,) in s.execute(text("SELECT password_hash FROM users"))]
        digests = {d for (d,) in s.execute(text("SELECT token_digest FROM api_tokens"))}
    assert all(h.startswith("scrypt-v1$") and PASSWORD not in h for h in hashes)
    assert env.tokens["alice"] not in digests and all(re.fullmatch(r"[0-9a-f]{64}", d) for d in digests)


def test_lockout_after_repeated_failures(env):
    for _ in range(env.settings.login_max_failures):
        assert env.client.post("/auth/token", json={"username": "bob", "password": "wrong-password-123"}
                               ).status_code == 401
    r = env.client.post("/auth/token", json={"username": "bob", "password": PASSWORD})
    assert r.status_code == 429 and r.json()["error"]["code"] == "account_locked"


def test_unknown_user_and_wrong_password_look_identical(env):
    a = env.client.post("/auth/token", json={"username": "nobody-here", "password": "whatever-123456"})
    b = env.client.post("/auth/token", json={"username": "alice", "password": "whatever-123456"})
    assert a.status_code == b.status_code == 401 and a.json()["error"]["code"] == b.json()["error"]["code"]


def test_login_rate_limited(env):
    codes = [env.client.post("/auth/token", json={"username": f"x{i}-user", "password": "p" * 12}).status_code
             for i in range(12)]
    assert codes[-1] == 429


def test_upload_size_limit_enforced(env):
    big = ("big.txt", b"A" * (env.settings.max_request_mib * 1024 * 1024 + 200_000))
    r = submit(env, "alice", generated("CLM-BIG-1"), files=[big])
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"


def test_missing_or_bad_idempotency_key(env):
    r = env.client.post("/claims", headers=env.h("alice"), data={"claim": json.dumps(generated("CLM-K-1"))})
    assert r.status_code == 422
    r = submit(env, "alice", generated("CLM-K-1"), key="../../etc", files=[estimate()])
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_idempotency_key"


def test_client_filename_never_becomes_a_path(env):
    r = submit(env, "alice", generated("CLM-PATH-1"), files=[("../../../../tmp/evil.txt", estimate()[1])])
    assert r.status_code == 202
    stored = [p.name for p in env.settings.object_store_root.rglob("*") if p.is_file()]
    assert stored and all(re.fullmatch(r"art-[0-9a-f]{16}", n) for n in stored)
    assert not any("evil" in str(p) for p in env.settings.object_store_root.rglob("*"))


def test_error_bodies_leak_nothing_and_do_not_echo_input(env):
    secret = "SuperSecretPasswordValue-123"
    r = env.client.post("/auth/token", json={"username": "a" * 100, "password": secret})
    assert r.status_code == 422
    body = r.text
    assert secret not in body and "Traceback" not in body and "/Users/" not in body
    assert set(r.json()) == {"error"} and set(r.json()["error"]) == {"code", "message", "request_id"}
    r = env.client.get("/claims/%2e%2e%2f%2e%2e%2fetc%2fpasswd", headers=env.h("aude"))
    assert r.status_code == 404 and "passwd" not in r.text


def test_security_headers(env):
    r = env.client.get("/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["Cache-Control"] == "no-store"
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Request-ID"]
