"""Mac-side import of a Colab bundle: integrity first, then the ONNX Runtime check."""

from __future__ import annotations

import json
import zipfile

import pytest

pytest.importorskip("onnxruntime")
import import_bundle as ib  # noqa: E402
import rfdetr_onnx as ro  # noqa: E402

from .test_validate_onnx import make_bundle  # noqa: E402


def zip_bundle(tmp_path, *, tamper=None, extra=None):
    b = make_bundle(tmp_path)
    files = sorted(p for p in b.rglob("*") if p.is_file())
    (b / "bundle_manifest.json").write_text(json.dumps({str(p.relative_to(b)): ro.sha256_file(p) for p in files}))
    if tamper:
        tamper(b)
    z = tmp_path / "test.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for p in sorted(b.rglob("*")):
            if p.is_file():
                zf.write(p, f"test/{p.relative_to(b)}")
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return z


def run(tmp_path, z, **kw):
    return ib.import_bundle(z, models_dir=tmp_path / "models", results_dir=tmp_path / "results", runs=2, **kw)


def test_import_verifies_then_passes(tmp_path):
    r = run(tmp_path, zip_bundle(tmp_path))
    assert r["result"] == "PASS" and r["run_id"] == "test"
    assert (tmp_path / "models" / "test" / "model.onnx").exists()
    rep = json.loads((tmp_path / "results" / "test" / "mac_ort_check.json").read_text())
    assert rep["result"] == "PASS" and len(rep["archive_sha256"]) == 64
    assert not (tmp_path / "models" / ".staging").exists()
    with pytest.raises(ib.BundleError, match="already exists"):
        run(tmp_path, zip_bundle(tmp_path / "again"))
    assert run(tmp_path, zip_bundle(tmp_path / "again2"), force=True)["result"] == "PASS"


def test_tampered_file_is_refused(tmp_path):
    z = zip_bundle(tmp_path, tamper=lambda b: (b / "parity" / "reference.json").write_text("{}"))
    with pytest.raises(ib.BundleError, match="sha256 mismatch"):
        run(tmp_path, z)
    assert not (tmp_path / "models" / "test").exists()


def test_unlisted_file_is_refused(tmp_path):
    with pytest.raises(ib.BundleError, match="not in bundle_manifest"):
        run(tmp_path, zip_bundle(tmp_path, extra={"test/payload.py": "print('hi')"}))


def test_zip_slip_is_refused(tmp_path):
    with pytest.raises(ValueError, match="unsafe"):
        run(tmp_path, zip_bundle(tmp_path, extra={"../../evil.txt": "x"}))
    assert not (tmp_path / "evil.txt").exists()


def test_cli_reports_refusal(tmp_path, capsys):
    z = zip_bundle(tmp_path, extra={"second/x.txt": "x"})
    assert ib.main([str(z), "--models-dir", str(tmp_path / "m"), "--results-dir", str(tmp_path / "r")]) == 2
    assert "IMPORT REFUSED" in capsys.readouterr().err
