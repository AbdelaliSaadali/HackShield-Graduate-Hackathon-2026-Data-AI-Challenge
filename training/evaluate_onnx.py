"""Evaluate an exported RF-DETR ONNX bundle on a COCO split, through the exact deployed path
(ONNX Runtime CPU + rfdetr_onnx pre/post-processing). Runs in Colab (pinned venv) and on the Mac.

    # valid split: choose the operating thresholds
    python evaluate_onnx.py --bundle B --split DATA/valid --choose-thresholds --out B/metrics/valid.json
    # held-out test split: report with the frozen thresholds
    python evaluate_onnx.py --bundle B --split DATA/test --thresholds B/metrics/valid.json \
        --out B/metrics/test.json --predictions B/metrics/test_predictions.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

import det_metrics
import rfdetr_onnx as ro
from validate_onnx import environment, load_bundle

MAX_DETS = 100  # COCO maxDets, so our AP@50 is comparable with pycocotools
MIN_SCORE = 0.01


def evaluate(bundle: Path, split: Path, *, thresholds: dict[str, float] | None = None, threads: int | None = None,
             limit: int | None = None, n_boot: int = 1000, predictions_out: Path | None = None,
             progress_every: int = 250) -> dict[str, Any]:
    model, card = load_bundle(bundle, threads)
    coco = json.loads((split / "_annotations.coco.json").read_text(encoding="utf-8"))
    cat_ids = sorted(c["id"] for c in coco["categories"])  # model class k <-> category cat_ids[k]
    if [c["name"] for c in sorted(coco["categories"], key=lambda c: c["id"])] != card["class_names"]:
        raise ValueError("dataset categories do not match the model's class names/order")
    by_img: dict[int, list[dict[str, Any]]] = {}
    for a in coco["annotations"]:
        by_img.setdefault(a["image_id"], []).append(a)
    images = sorted(coco["images"], key=lambda i: i["id"])[:limit]
    ev = det_metrics.Evaluator(card["class_names"])
    preds: list[dict[str, Any]] = []
    timings: list[dict[str, float]] = []
    t0 = time.time()
    for n, im in enumerate(images, 1):
        img = ro.load_image(split / im["file_name"])
        dets, t = model.predict(img, min_score=MIN_SCORE)
        dets = dets[:MAX_DETS]
        timings.append(t)
        anns = by_img.get(im["id"], [])
        gt = [[a["bbox"][0], a["bbox"][1], a["bbox"][0] + a["bbox"][2], a["bbox"][1] + a["bbox"][3]] for a in anns]
        ev.add(gt, [cat_ids.index(a["category_id"]) for a in anns],
               [[d.x0, d.y0, d.x1, d.y1] for d in dets], [d.class_id for d in dets], [d.score for d in dets])
        preds += [{"image_id": im["id"], "category_id": cat_ids[d.class_id], "score": round(d.score, 5),
                   "bbox": [round(d.x0, 2), round(d.y0, 2), round(d.x1 - d.x0, 2), round(d.y1 - d.y0, 2)]}
                  for d in dets]
        if progress_every and n % progress_every == 0:
            rate = n / (time.time() - t0)
            print(f"  {n}/{len(images)} images, {rate:.2f} img/s, ~{(len(images) - n) / rate / 60:.1f} min left",
                  flush=True)
    chosen = ev.choose_thresholds() if thresholds is None else thresholds
    report = ev.report({k: v for k, v in chosen.items() if k in ("t_high", "t_low")}, n_boot=n_boot)
    report.update({
        "split": split.name, "thresholds": chosen, "threshold_sweep": ev.sweep(),
        "max_dets_per_image": MAX_DETS, "min_score": MIN_SCORE,
        "latency_ms": {k: det_metrics.latency_stats([t[k] for t in timings])
                       for k in ("total_ms", "forward_ms", "pre_ms", "post_ms")},
        "threads": threads or "onnxruntime default", "environment": environment(),
        "model": {"run_id": card.get("run_id"), "sha256": model.sha256},
        "elapsed_s": round(time.time() - t0, 1),
    })
    if predictions_out:
        predictions_out.parent.mkdir(parents=True, exist_ok=True)
        predictions_out.write_text(json.dumps(preds), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate an RF-DETR ONNX bundle on a COCO split")
    ap.add_argument("--bundle", type=Path, required=True)
    ap.add_argument("--split", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--choose-thresholds", action="store_true", help="valid split only")
    g.add_argument("--thresholds", type=Path, help="a report written with --choose-thresholds")
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--bootstrap", type=int, default=1000)
    ap.add_argument("--predictions", type=Path, default=None)
    a = ap.parse_args(argv)
    th = None if a.choose_thresholds else json.loads(a.thresholds.read_text(encoding="utf-8"))["thresholds"]
    rep = evaluate(a.bundle, a.split, thresholds=th, threads=a.threads, limit=a.limit, n_boot=a.bootstrap,
                   predictions_out=a.predictions)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rep, indent=1, default=lambda o: o.item() if isinstance(o, np.generic) else str(o)),
                     encoding="utf-8")
    m = rep["at_thresholds"]["t_high"]["micro"]
    print(f"{rep['split']}: mAP50={rep['map50']:.3f}  P={m['precision']:.3f} R={m['recall']:.3f} F1={m['f1']:.3f} "
          f"@t_high={rep['thresholds']['t_high']}  latency p50={rep['latency_ms']['total_ms']['p50_ms']:.0f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
