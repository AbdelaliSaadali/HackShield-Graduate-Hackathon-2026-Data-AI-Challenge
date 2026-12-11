from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.intake.fixtures import form_bytes, resolve_attachments
from app.orchestration.pipeline import Pipeline, PipelineConfig
from app.paths import REPO_ROOT, SYNTHETIC_DIR

CLAIMS = SYNTHETIC_DIR / "claims.json"


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def official_claims() -> list[dict]:
    return json.loads((SYNTHETIC_DIR / "claims.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def expected_results() -> dict[str, dict]:
    """TEST ORACLE ONLY. Runtime code must never read this file (see tests/security)."""
    rows = json.loads((SYNTHETIC_DIR / "expected-results.json").read_text(encoding="utf-8"))
    return {r["claim_id"]: r for r in rows}


@pytest.fixture(scope="session")
def pipeline() -> Pipeline:
    return Pipeline(config=PipelineConfig())  # full isolation: extractor + arbiter child processes


@pytest.fixture(scope="session")
def official_runs(pipeline, official_claims):
    return {e["claim_id"]: pipeline.process(form_bytes(e), resolve_attachments(CLAIMS, e)) for e in official_claims}
