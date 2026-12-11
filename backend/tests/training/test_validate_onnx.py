"""End-to-end: write-reference then check, with a real ONNX Runtime session on a tiny RF-DETR-shaped model."""

from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

import pytest

pytest.importorskip("onnxruntime")
pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

import rfdetr_onnx as ro  # noqa: E402
import validate_onnx as vo  # noqa: E402

from .tiny_onnx import build  # noqa: E402


def make_bundle(root: Path, seed: int = 0) -> Path:
    b = root / "bundle"
    (b / "parity" / "images").mkdir(parents=True)
    build(b / "model.onnx", seed=seed)
    card = {"run_id": "test", "architecture": "tiny", "resolution": [32, 32], "class_names": ["a", "b", "c"],
            "onnx_sha256": ro.sha256_file(b / "model.onnx"), "decode": {"background_slot": -1, "num_select": 18}}
    (b / "model_card.json").write_text(json.dumps(card))
    rnd = random.Random(1)
    for i in range(4):
        Image.new("RGB", (80, 60), tuple(rnd.randrange(256) for _ in range(3))).save(
            b / "parity" / "images" / f"p{i}.jpg", "JPEG")
    vo.write_reference(b)
    return b


def failed(rep) -> set[str]:
    return {c["name"] for c in rep["checks"] if not c["ok"]}


def test_round_trip_passes(tmp_path):
    rep = vo.check(make_bundle(tmp_path), runs=8)
    assert rep["result"] == "PASS", failed(rep)
    assert rep["latency"]["total_ms"]["n"] == 8 and rep["peak_rss_mb"] > 0
    assert rep["environment"]["onnxruntime"] == "1.23.2"


def test_tampered_parity_image_fails(tmp_path):
    b = make_bundle(tmp_path)
    Image.new("RGB", (80, 60), "white").save(b / "parity" / "images" / "p0.jpg", "JPEG")
    assert "parity image p0.jpg unchanged" in failed(vo.check(b, runs=2))


def test_different_model_fails_parity(tmp_path):
    b = make_bundle(tmp_path)
    build(b / "model.onnx", seed=99)  # a different model, with a card that claims its hash
    card = json.loads((b / "model_card.json").read_text())
    card["onnx_sha256"] = ro.sha256_file(b / "model.onnx")
    (b / "model_card.json").write_text(json.dumps(card))
    f = failed(vo.check(b, runs=2))
    assert {"reference was made from this exact model", "detections match the Colab reference"} <= f


def test_hash_mismatch_refuses_to_load(tmp_path):
    b = make_bundle(tmp_path)
    shutil.copy(b / "model.onnx", tmp_path / "orig.onnx")
    build(b / "model.onnx", seed=5)  # swapped file, card unchanged
    rep = vo.check(b, runs=2)
    assert rep["result"] == "FAIL" and "model loads with ONNX Runtime CPU (sha256 verified)" in failed(rep)


def test_cli_exit_codes(tmp_path, capsys):
    b = make_bundle(tmp_path)
    assert vo.main(["check", "--bundle", str(b), "--runs", "2", "--out", str(tmp_path / "r.json")]) == 0
    assert json.loads((tmp_path / "r.json").read_text())["result"] == "PASS"
    assert "RESULT: PASS" in capsys.readouterr().out


def test_evaluate_on_a_coco_split(tmp_path):
    import evaluate_onnx as eo

    b = make_bundle(tmp_path)
    split = tmp_path / "valid"
    split.mkdir()
    images, anns = [], []
    for i in range(5):
        Image.new("RGB", (80, 60), (40 * i, 100, 200 - 30 * i)).save(split / f"{i}.jpg", "JPEG")
        images.append({"id": i + 1, "file_name": f"{i}.jpg", "width": 80, "height": 60})
        anns.append({"id": i + 1, "image_id": i + 1, "category_id": 1 + i % 3, "bbox": [0, 0, 40, 30],
                     "area": 1200, "iscrowd": 0})
    cats = [{"id": k + 1, "name": n} for k, n in enumerate(["a", "b", "c"])]
    (split / "_annotations.coco.json").write_text(json.dumps({"images": images, "annotations": anns,
                                                              "categories": cats}))
    out, preds = tmp_path / "m" / "valid.json", tmp_path / "m" / "pred.json"
    assert eo.main(["--bundle", str(b), "--split", str(split), "--choose-thresholds", "--out", str(out),
                    "--bootstrap", "20", "--predictions", str(preds)]) == 0
    rep = json.loads(out.read_text())
    assert rep["images"] == 5 and 0 <= rep["map50"] <= 1 and rep["latency_ms"]["total_ms"]["n"] == 5
    assert {"t_high", "t_low"} <= set(rep["thresholds"])
    p = json.loads(preds.read_text())
    assert p and {x["category_id"] for x in p} <= {1, 2, 3} and all(len(x["bbox"]) == 4 for x in p)
    test_out = tmp_path / "m" / "test.json"
    assert eo.main(["--bundle", str(b), "--split", str(split), "--thresholds", str(out), "--out", str(test_out),
                    "--bootstrap", "0"]) == 0
    assert json.loads(test_out.read_text())["thresholds"] == rep["thresholds"]  # frozen, not re-chosen
    cats[0]["name"] = "zzz"
    (split / "_annotations.coco.json").write_text(json.dumps({"images": images, "annotations": anns,
                                                              "categories": cats}))
    with pytest.raises(ValueError, match="class names"):
        eo.evaluate(b, split, n_boot=0)
