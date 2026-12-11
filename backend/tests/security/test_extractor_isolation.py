"""Extractors run in isolated child processes with deadlines and denied capabilities (CT-014, CT-023)."""

from __future__ import annotations

import base64
import json
import subprocess
import sys

from app.extractors import runner
from app.paths import DATA_ROOT
from tests.helpers import ctx, minimal_pdf

ESTIMATE = (DATA_ROOT / "sample-claim" / "repair-estimate.txt").read_bytes()


def test_isolated_run_matches_inprocess_result():
    c = ctx(ESTIMATE, "text/plain")
    iso = runner.run_isolated("document", c, deadline_s=20)
    inp = runner.run_inprocess("document", c)
    assert iso.error is None and iso.proposal is not None
    assert iso.proposal.model_dump() == inp.proposal.model_dump()


def test_isolated_pdf_extraction_works_under_sandbox():
    pdf = minimal_pdf(["DEVIS DE REPARATION", "Montant total TTC: 990 EUR", "Date du devis: 2026-11-20"])
    out = runner.run_isolated("document", ctx(pdf, "application/pdf"), deadline_s=20)
    assert out.error is None
    assert {c.field: c.value for c in out.proposal.claims}["repair_amount_total"] == "990.00"


def test_timeout_kills_child_and_returns_named_error(monkeypatch):
    # A job that never finishes: point the runner at a child that sleeps.
    real_run = subprocess.run

    def slow_run(cmd, **kw):
        return real_run([sys.executable, "-c", "import time; time.sleep(30)"], **kw)

    monkeypatch.setattr(runner.subprocess, "run", slow_run)
    out = runner.run_isolated("document", ctx(ESTIMATE, "text/plain"), deadline_s=1, retries=1)
    assert out.proposal is None
    assert out.error.code == "job_timeout" and out.attempts == 2


def test_garbage_child_output_is_rejected(monkeypatch):
    real_run = subprocess.run

    def bad_run(cmd, **kw):
        return real_run([sys.executable, "-c", "print('{\"status\": \"ok\"}')"], **kw)

    monkeypatch.setattr(runner.subprocess, "run", bad_run)
    out = runner.run_isolated("document", ctx(ESTIMATE, "text/plain"), deadline_s=10)
    assert out.proposal is None and out.error.code == "extraction_failed"


def _run_child(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=20,
                          env={"PATH": "/usr/bin:/bin"})


def test_sandbox_denies_reading_claim_files_network_and_processes():
    target = str(DATA_ROOT / "sample-claim" / "repair-estimate.txt")
    code = f"""
from app.sandbox import deny_capabilities, CapabilityDenied
deny_capabilities(allow_imports=True)
results = []
for name, fn in [
    ("read_data", lambda: open({target!r}, "rb").read()),
    ("write_tmp", lambda: open("/tmp/vericlaim-sandbox-probe", "w")),
    ("socket", lambda: __import__("socket").create_connection(("127.0.0.1", 9), 1)),
    ("subprocess", lambda: __import__("subprocess").run(["true"])),
    ("system", lambda: __import__("os").system("true")),
]:
    try:
        fn(); results.append(name + ":ALLOWED")
    except CapabilityDenied:
        results.append(name + ":denied")
    except Exception as e:
        results.append(name + ":" + type(e).__name__)
print(",".join(results))
"""
    out = _run_child(code)
    assert out.returncode == 0, out.stderr
    assert "ALLOWED" not in out.stdout, out.stdout
    assert out.stdout.strip().count("denied") == 5


def test_worker_entrypoint_contract():
    c = ctx(ESTIMATE, "text/plain")
    job = json.dumps({"extractor": "document", "context": c.model_dump(mode="json", exclude={"content"}),
                      "content_b64": base64.b64encode(ESTIMATE).decode()})
    out = subprocess.run([sys.executable, "-I", "-m", "app.extractors.worker"], input=job, capture_output=True,
                         text=True, timeout=20, env={"PATH": "/usr/bin:/bin"}, cwd="/")
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["generation"] == "gen-1"
