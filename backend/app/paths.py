"""Repository-relative locations of trusted, version-controlled inputs.

Only trusted code (intake fixtures loader, policy registry, snapshot schema check, tests)
imports this module. The blind arbiter must not (enforced by tests/security).
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
OFFICIAL_SCHEMA = REPO_ROOT / "contracts" / "evidence-store.schema.json"
DATA_ROOT = REPO_ROOT / "data"
SYNTHETIC_DIR = DATA_ROOT / "synthetic-dataset"
CONFIG_DIR = REPO_ROOT / "configs"
