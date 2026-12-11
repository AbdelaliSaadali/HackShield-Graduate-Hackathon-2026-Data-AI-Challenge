"""CT-004: the arbiter sees only the frozen snapshot; no raw files, DB, network or tools."""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys

from app.decision import arbiter
from app.paths import REPO_ROOT

ARBITER_SRC = REPO_ROOT / "backend" / "app" / "decision" / "arbiter.py"
ALLOWED_STDLIB = {"__future__", "hashlib", "decimal", "datetime", "typing"}


def _imports(path):
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                yield n.name, 0
        elif isinstance(node, ast.ImportFrom):
            yield node.module or "", node.level


def test_static_import_allowlist():
    for mod, level in _imports(ARBITER_SRC):
        if level == 0:
            assert mod.split(".")[0] in ALLOWED_STDLIB, f"arbiter imports {mod}"
        else:
            assert mod.startswith("domain"), f"arbiter imports relative module {mod}"


def _code_only(path) -> str:
    """Source without docstrings/comments, so prose about forbidden things does not count."""
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                and isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
            body.pop(0)
    return ast.unparse(tree)


def test_arbiter_source_has_no_io_calls():
    src = _code_only(ARBITER_SRC)
    for token in ("open(", "Path(", "subprocess", "socket", "requests", "httpx", "os.", "sqlalchemy",
                  "expected-results", "CLM-SYN"):
        assert token not in src, token


def test_validator_does_not_import_arbiter():
    src = (REPO_ROOT / "backend" / "app" / "decision" / "validator.py").read_text()
    assert "arbiter" not in {m for m, _ in _imports(REPO_ROOT / "backend/app/decision/validator.py")}
    assert "import arbiter" not in src and "from .arbiter" not in src and "arbitrate" not in src


def test_ct004_arbiter_runs_with_raw_files_gone_and_capabilities_denied(official_runs, tmp_path):
    """Run the arbiter in a fresh sandboxed process, from a copy of the snapshot, with the raw
    artifacts deleted and data/ unreachable (file, network and process access denied)."""
    r = official_runs["CLM-SYN-001"]
    shutil.rmtree(REPO_ROOT / "var" / "private-artifacts", ignore_errors=True)
    out = subprocess.run([sys.executable, "-I", "-m", "app.decision.arbiter_entry"], input=r.snapshot.canonical,
                         capture_output=True, timeout=30, env={"PATH": "/usr/bin:/bin"}, cwd=tmp_path)
    assert out.returncode == 0, out.stderr.decode()[-500:]
    from app.domain.decisions import DecisionProposal

    p = DecisionProposal.model_validate_json(out.stdout)
    assert (p.disposition, p.route) == ("covered", "automatic")
    assert p == r.proposal.model_copy(update={})  # identical to the pipeline's proposal


def test_arbiter_child_cannot_read_raw_data_or_network():
    code = """
from app.sandbox import deny_capabilities, CapabilityDenied
import app.decision.arbiter_entry  # noqa
deny_capabilities(allow_imports=True)
res = []
for fn in (lambda: open('%s','rb'), lambda: __import__('socket').create_connection(('1.1.1.1',80),1)):
    try: fn(); res.append('ALLOWED')
    except CapabilityDenied: res.append('denied')
print(res)
""" % (REPO_ROOT / "data" / "synthetic-dataset" / "claims.json")
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=20,
                         env={"PATH": "/usr/bin:/bin"})
    assert out.stdout.strip() == "['denied', 'denied']", out.stderr


def test_arbiter_is_deterministic(official_runs):
    r = official_runs["CLM-SYN-003"]
    assert arbiter.arbitrate_canonical(r.snapshot.canonical) == arbiter.arbitrate_canonical(r.snapshot.canonical)
