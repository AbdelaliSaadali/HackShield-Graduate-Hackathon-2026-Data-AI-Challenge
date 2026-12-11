"""Validate an exported RF-DETR ONNX bundle with ONNX Runtime (no torch).

Same script, two places:
  1. Colab, inside an isolated venv pinned to the Mac's versions:  write-reference  (records outputs)
  2. The Intel Mac (.venv, `[vision]` extra):                         check            (compares + times)

Bundle layout (produced by the notebook):
  model.onnx, model_card.json, parity/images/*.jpg, parity/reference.json, parity/raw/*.npz

    python training/validate_onnx.py check --bundle var/models/<run_id> [--threads 6] [--runs 40]
"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import PIL

import det_metrics
import rfdetr_onnx as ro

PINNED = {"onnxruntime": "1.23.2", "numpy": "2.3.5", "Pillow": "13.0.0"}  # = pyproject [vision] extra
PARITY_MIN_SCORE, PARITY_SLACK = 0.25, 0.05
TOL = {"iou": 0.98, "px": 0.5, "score": 0.01, "raw_boxes": 1e-2, "raw_logits": 1e-1}


def _same_box(a: list[float], b: list[float]) -> bool:
    """IoU >= 0.98, or every corner within 0.5 px (boxes clipped to zero width have IoU 0 with themselves)."""
    if max(abs(x - y) for x, y in zip(a, b, strict=True)) <= TOL["px"]:
        return True
    return det_metrics.iou_matrix([a], [b])[0, 0] >= TOL["iou"]


def environment() -> dict[str, Any]:
    import onnxruntime as ort

    return {"platform": platform.platform(), "machine": platform.machine(), "processor": platform.processor(),
            "python": platform.python_version(), "onnxruntime": ort.__version__, "numpy": np.__version__,
            "Pillow": PIL.__version__, "cpu_count": __import__("os").cpu_count()}


def load_bundle(bundle: Path, threads: int | None) -> tuple[ro.RFDETROnnx, dict[str, Any]]:
    card = json.loads((bundle / "model_card.json").read_text(encoding="utf-8"))
    model = ro.RFDETROnnx(bundle / "model.onnx", expected_sha256=card["onnx_sha256"], threads=threads,
                          background_slot=card["decode"]["background_slot"], num_select=card["decode"]["num_select"])
    return model, card


def write_reference(bundle: Path, threads: int | None = None) -> dict[str, Any]:
    model, _ = load_bundle(bundle, threads)
    raw_dir = bundle / "parity" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    images = []
    for p in sorted((bundle / "parity" / "images").glob("*.jpg")):
        img = ro.load_image(p)
        boxes, logits, _ = model.raw(img)
        np.savez(raw_dir / f"{p.stem}.npz", boxes=boxes, logits=logits)
        dets = ro.decode(boxes, logits, img.width, img.height, background_slot=model.background_slot,
                         num_select=model.num_select, min_score=PARITY_MIN_SCORE - PARITY_SLACK)
        images.append({"file": p.name, "sha256": ro.sha256_file(p), "detections": [d.as_list() for d in dets]})
    ref = {"model_sha256": model.sha256, "environment": environment(), "images": images}
    (bundle / "parity" / "reference.json").write_text(json.dumps(ref, indent=1), encoding="utf-8")
    return ref


def _agree(a: list[list[float]], b: list[list[float]]) -> tuple[int, list[str]]:
    """Every detection of `a` with score >= PARITY_MIN_SCORE must have a twin in `b`."""
    problems, n = [], 0
    for d in a:
        if d[1] < PARITY_MIN_SCORE:
            continue
        n += 1
        twins = [e for e in b if e[0] == d[0] and abs(e[1] - d[1]) <= TOL["score"] and _same_box(d[2:], e[2:])]
        if not twins:
            problems.append(f"class {int(d[0])} score {d[1]:.3f} box {d[2:]} has no twin")
    return n, problems


def check(bundle: Path, threads: int | None = None, runs: int = 40) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: Any = None) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    env = environment()
    for pkg, v in PINNED.items():
        add(f"{pkg}=={v}", env[pkg] == v, env[pkg])
    try:
        model, card = load_bundle(bundle, threads)
    except Exception as exc:  # noqa: BLE001 - any load failure is the answer
        add("model loads with ONNX Runtime CPU (sha256 verified)", False, f"{type(exc).__name__}: {exc}")
        return {"result": "FAIL", "checks": checks, "environment": env}
    desc = model.describe()
    add("model loads with ONNX Runtime CPU (sha256 verified)", True, desc)
    add("input is 1x3xHxW float at the trained resolution", desc["input"][2:] == card["resolution"], desc["input"])
    add("logit slots = classes + background", desc["logit_slots"] == len(card["class_names"]) + 1,
        desc["logit_slots"])

    ref = json.loads((bundle / "parity" / "reference.json").read_text(encoding="utf-8"))
    add("reference was made from this exact model", ref["model_sha256"] == model.sha256)
    worst = {"boxes": 0.0, "logits": 0.0}
    compared, disagreements, timings, imgs = 0, [], [], []
    for item in ref["images"]:
        p = bundle / "parity" / "images" / item["file"]
        if ro.sha256_file(p) != item["sha256"]:
            add(f"parity image {item['file']} unchanged", False)
            continue
        img = ro.load_image(p)
        imgs.append(img)
        boxes, logits, _ = model.raw(img)
        r = np.load(bundle / "parity" / "raw" / f"{Path(item['file']).stem}.npz", allow_pickle=False)
        worst["boxes"] = max(worst["boxes"], float(np.abs(boxes - r["boxes"]).max()))
        worst["logits"] = max(worst["logits"], float(np.abs(logits - r["logits"]).max()))
        dets = [d.as_list() for d in ro.decode(boxes, logits, img.width, img.height,
                                                background_slot=model.background_slot, num_select=model.num_select,
                                                min_score=PARITY_MIN_SCORE - PARITY_SLACK)]
        n1, p1 = _agree(item["detections"], dets)
        n2, p2 = _agree(dets, item["detections"])
        compared += n1 + n2
        disagreements += [f"{item['file']}: {x}" for x in p1 + p2]
    add("raw outputs match the Colab reference", worst["boxes"] <= TOL["raw_boxes"] and
        worst["logits"] <= TOL["raw_logits"], {"max_abs_diff": worst, "tolerance": TOL})
    add("detections match the Colab reference", compared > 0 and not disagreements,
        {"detections_compared": compared, "disagreements": disagreements[:10]})

    for img in imgs[:3]:
        model.predict(img)  # warm-up
    for k in range(runs if imgs else 0):
        _, t = model.predict(imgs[k % len(imgs)])
        timings.append(t)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_mb = rss / 1e6 if sys.platform == "darwin" else rss / 1e3
    latency = {k: det_metrics.latency_stats([t[k] for t in timings]) for k in ("total_ms", "forward_ms", "pre_ms")}
    latency["threads"] = threads or "onnxruntime default"
    add("inference latency measured", bool(timings), latency["total_ms"])
    result = "PASS" if all(c["ok"] for c in checks) else "FAIL"
    return {"result": result, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "bundle": str(bundle),
            "model": {"run_id": card.get("run_id"), "architecture": card.get("architecture"),
                      "sha256": model.sha256}, "environment": env, "checks": checks, "latency": latency,
            "peak_rss_mb": round(rss_mb, 1)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate an RF-DETR ONNX bundle with ONNX Runtime")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write-reference")
    w.add_argument("--bundle", type=Path, required=True)
    w.add_argument("--threads", type=int, default=None)
    c = sub.add_parser("check")
    c.add_argument("--bundle", type=Path, required=True)
    c.add_argument("--threads", type=int, default=None)
    c.add_argument("--runs", type=int, default=40)
    c.add_argument("--out", type=Path, default=None)
    a = ap.parse_args(argv)
    if a.cmd == "write-reference":
        ref = write_reference(a.bundle, a.threads)
        print(f"reference written for {len(ref['images'])} images "
              f"(onnxruntime {ref['environment']['onnxruntime']})")
        return 0
    rep = check(a.bundle, a.threads, a.runs)
    text = json.dumps(rep, indent=2)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text, encoding="utf-8")
    for ch in rep["checks"]:
        print(("PASS " if ch["ok"] else "FAIL ") + ch["name"])
    lat = rep.get("latency", {}).get("total_ms", {})
    if lat.get("n"):
        print(f"latency total p50={lat['p50_ms']:.0f} ms p95={lat['p95_ms']:.0f} ms (n={lat['n']}), "
              f"peak RSS {rep['peak_rss_mb']} MB")
    print(f"RESULT: {rep['result']}")
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
