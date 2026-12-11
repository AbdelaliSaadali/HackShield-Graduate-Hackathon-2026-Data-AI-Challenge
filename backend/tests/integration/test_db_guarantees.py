"""Database-level guarantees: append-only tables, audit chain, migrations, constraints."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.storage import audit
from app.storage.models import Base

from .conftest import alembic_config
from .helpers import official, submit_and_process

IMMUTABLE = ["evidence_snapshots", "automated_decisions", "review_actions", "audit_events"]


@pytest.fixture
def processed(env):
    submit_and_process(env, "alice", official("CLM-SYN-002"))
    t = env.client.get("/review/tasks", headers=env.h("rita")).json()[0]
    r = env.client.post(f"/review/tasks/{t['task_id']}/claim", headers=env.h("rita"),
                        json={"expected_version": t["version"]})
    assert r.status_code == 200
    return env


@pytest.mark.parametrize("table", IMMUTABLE)
@pytest.mark.parametrize("stmt", ["UPDATE {t} SET created_at = created_at", "DELETE FROM {t}", "TRUNCATE {t} CASCADE"])
def test_append_only_tables_reject_mutation_even_via_raw_sql(processed, table, stmt):
    if table == "audit_events":
        stmt = stmt.replace("created_at = created_at", "status = status")
    with processed.database.engine.connect() as c, pytest.raises(DBAPIError) as exc:
        c.execute(text(stmt.format(t=table)))
    assert "append-only" in str(exc.value)


def test_override_without_reason_blocked_by_db_constraint(processed):
    with processed.database.engine.begin() as c, pytest.raises(IntegrityError):
        c.execute(text("INSERT INTO review_actions (action_id, task_id, claim_id, decision_id, actor_user_id, action, "
                       "reason, task_version) SELECT 'act-x', task_id, claim_id, decision_id, assigned_to, 'override', "
                       "'short', 1 FROM review_tasks LIMIT 1"))


def test_audit_chain_verifies_and_detects_tampering(processed, pg_url):
    with processed.database.session() as s:
        ok, n, bad = audit.verify(s)
    assert ok and n > 10 and bad is None
    r = processed.client.get("/audit/verify", headers=processed.h("aude")).json()
    assert r["chain_ok"] is True
    # Tamper as a superuser who bypasses the trigger: the chain still exposes it.
    eng = create_engine(pg_url)
    with eng.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE audit_events SET status = 'forged' WHERE seq = (SELECT min(seq) + 3 FROM audit_events)"))
    eng.dispose()
    r = processed.client.get("/claims/CLM-SYN-002/audit", headers=processed.h("aude")).json()
    assert r["chain_ok"] is False and r["first_bad_event_id"]


def test_audit_payloads_hold_no_raw_document_text(processed):
    with processed.database.session() as s:
        blob = " ".join(str(p) for (p,) in s.execute(text("SELECT payload::text FROM audit_events")))
    for raw in ("Front impact at low speed", "correct-horse-battery-staple"):
        assert raw not in blob


def test_migrations_roundtrip_and_match_models(pg_url):
    eng = create_engine(pg_url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS mig_check CASCADE; CREATE SCHEMA mig_check"))
    url = pg_url + ("&" if "?" in pg_url else "?") + "options=-csearch_path%3Dmig_check"
    cfg = alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    e2 = create_engine(url)
    with e2.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata)
        triggers = c.execute(text("SELECT count(*) FROM pg_trigger t JOIN pg_class r ON r.oid = t.tgrelid "
                                  "JOIN pg_namespace n ON n.oid = r.relnamespace "
                                  "WHERE n.nspname = 'mig_check' AND t.tgname LIKE '%append_only'")).scalar()
    e2.dispose()
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA mig_check CASCADE"))
    eng.dispose()
    assert diff == [] and triggers == 4
