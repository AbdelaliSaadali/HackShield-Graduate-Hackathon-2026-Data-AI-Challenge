"""PostgreSQL-backed fixtures. Requires `make up` (Docker). Set VERICLAIM_SKIP_DB=1 to skip these
tests explicitly (they are never skipped silently)."""

from __future__ import annotations

import os
import warnings
from dataclasses import dataclass, field

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.api.main import create_app
from app.orchestration.pipeline import Pipeline, PipelineConfig
from app.paths import REPO_ROOT
from app.services import accounts
from app.services.jobs import Worker
from app.settings import Settings
from app.storage.db import Database
from app.storage.objects import ObjectStore

with warnings.catch_warnings():  # Starlette warns about httpx at import time, before pytest filters apply
    warnings.filterwarnings("ignore", message="Using `httpx` with `starlette.testclient` is deprecated")
    from fastapi.testclient import TestClient

TABLES = ("review_actions", "review_tasks", "automated_decisions", "evidence_snapshots", "runs", "processing_jobs",
          "artifacts", "submissions", "claims", "api_tokens", "users", "audit_events")
PASSWORD = "correct-horse-battery-staple"
ROLES = {"alice": "submitter", "bob": "submitter", "rita": "reviewer", "ivan": "investigator",
         "aude": "auditor", "adam": "admin"}


def _env(key: str) -> str | None:
    from app.settings import _dotenv

    return os.environ.get(key) or _dotenv(REPO_ROOT / ".env").get(key)


def alembic_config(url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["url"] = url
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def pg_url() -> str:
    if os.environ.get("VERICLAIM_SKIP_DB") == "1":
        pytest.skip("VERICLAIM_SKIP_DB=1: PostgreSQL integration tests explicitly skipped")
    url = _env("TEST_DATABASE_URL")
    if not url:
        pytest.fail("TEST_DATABASE_URL is not configured: run `make env && make up`")
    eng = create_engine(url, connect_args={"connect_timeout": 3})
    try:
        with eng.begin() as c:
            c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"PostgreSQL test database unreachable ({type(exc).__name__}): run `make up`")
    finally:
        eng.dispose()
    command.upgrade(alembic_config(url), "head")
    return url


def wipe(url: str) -> None:
    """Test-only reset. Disabling triggers needs superuser rights the application never uses."""
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(f"TRUNCATE {', '.join(TABLES)} CASCADE"))
    eng.dispose()


@pytest.fixture(scope="session")
def shared_pipeline() -> Pipeline:
    return Pipeline(config=PipelineConfig())  # full isolation, as in production


@dataclass
class Env:
    settings: Settings
    database: Database
    store: ObjectStore
    client: TestClient
    pipeline: Pipeline
    users: dict = field(repr=False)
    tokens: dict = field(repr=False)

    def worker(self, worker_id: str | None = None) -> Worker:
        return Worker(self.database, self.store, self.settings, self.pipeline, worker_id)

    def h(self, name: str, **extra: str) -> dict:
        return {"Authorization": f"Bearer {self.tokens[name]}", **extra}


@pytest.fixture
def env(pg_url, tmp_path, shared_pipeline):
    wipe(pg_url)
    settings = Settings.load(env={"DATABASE_URL": pg_url, "OBJECT_STORE_ROOT": str(tmp_path / "objects"),
                                  "RETRY_BACKOFF_SECONDS": "0,0,0", "MAX_JOB_ATTEMPTS": "3",
                                  "JOB_LEASE_SECONDS": "60", "MAX_CLAIM_UPLOAD_MIB": "2"})
    database = Database(pg_url)
    store = ObjectStore(settings.object_store_root)
    app = create_app(settings, database, store)
    users, tokens = {}, {}
    with database.session() as s:
        for name, role in ROLES.items():
            users[name] = accounts.create_user(s, name, PASSWORD, role)
    with database.session() as s:
        for name in ROLES:
            tokens[name], _, _ = accounts.login(s, settings, name, PASSWORD)
    client = TestClient(app, raise_server_exceptions=False)
    yield Env(settings, database, store, client, shared_pipeline, users, tokens)
    client.close()
    database.dispose()
