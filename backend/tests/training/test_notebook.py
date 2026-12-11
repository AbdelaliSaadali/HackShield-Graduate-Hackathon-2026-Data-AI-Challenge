"""The Colab notebook is generated, self-contained, clean and in sync with the tested modules."""

from __future__ import annotations

import ast
import json
import re

import build_notebook as bn

NB = json.loads(bn.OUT.read_text(encoding="utf-8"))
CODE = ["".join(c["source"]) for c in NB["cells"] if c["cell_type"] == "code"]


def test_committed_notebook_is_regenerated():
    assert bn.OUT.read_text(encoding="utf-8") == bn.render(), "run: .venv/bin/python training/build_notebook.py"


def test_every_code_cell_is_valid_python():
    for src in CODE:
        body = src.split("\n", 1)[1] if src.startswith("%%writefile") else src
        ast.parse(body)


def test_embedded_modules_equal_repo_files():
    embedded = {m.group(1): src.split("\n", 1)[1] for src in CODE
                if (m := re.match(r"%%writefile /content/vericlaim/(\S+)", src))}
    assert sorted(embedded) == sorted(bn.MODULES)
    for name, body in embedded.items():
        assert body.rstrip("\n") == (bn.HERE / name).read_text(encoding="utf-8").rstrip("\n"), name
        assert bn.norm_hash(body) == bn.kit_hashes()[name]


def test_no_outputs_and_no_secrets():
    assert all(not c.get("outputs") and c.get("execution_count") is None
               for c in NB["cells"] if c["cell_type"] == "code")
    text = bn.OUT.read_text(encoding="utf-8")
    for pat in (r"KAGGLE_KEY\s*=\s*['\"]\w", r"\"key\"\s*:\s*\"[0-9a-f]{32}\"", r"ghp_[A-Za-z0-9]{20}",
                r"hf_[A-Za-z0-9]{20}", r"AKIA[0-9A-Z]{16}", r"password\s*=\s*['\"]"):
        assert not re.search(pat, text, re.I), pat
    assert "userdata.get" in text and "kaggle_credentials()" in text  # secrets only via Colab Secrets


def test_pins_licence_and_resume_guards_present():
    text = "\n".join(CODE)
    for pkg, ver in bn.PINS.items():
        assert ver in text, pkg
    assert 'rfdetr[train,onnx,loggers]' in text and "RFDETRNano, RFDETRSmall, RFDETRMedium" in text
    assert not re.search(r"RFDETR(Atto|Femto|Pico|XLarge|2XLarge)\b", text)  # PML-licensed variants
    for guard in ("lock_config", "find_resume_checkpoint", "DriveMirror", "split_manifest_sha256",
                  "write-reference", "--thresholds"):
        assert guard in text, guard
