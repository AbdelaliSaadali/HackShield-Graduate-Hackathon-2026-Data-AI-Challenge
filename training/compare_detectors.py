"""Common evaluation protocol for YOLO-family ONNX detectors on ONE held-out COCO split (benchmark only).

Every model gets exactly the same treatment, so differences come from the weights, not the harness:
  * same images (read with EXIF orientation applied, RGB), same order;
  * same preprocessing / decoding / NMS: training/yolo_onnx.py (letterbox 640 grey 114 bilinear, score floor
    0.001, per-class NMS IoU 0.7, top-100 boxes = COCO maxDets);
  * same metrics: training/det_metrics.py (COCO 101-point AP@50, same rule as pycocotools; mAP50-95 = mean
    over IoU 0.50:0.05:0.95), P/R/F1 at a FIXED 0.25 threshold chosen before seeing any result (no tuning on
    the test split), image bootstrap 95% CIs, a PAIRED bootstrap CI of the mAP50 difference between models
    (identical resamples), per-class AP50 / AP50-95, confusion matrix, calibration;
  * same runtime: onnxruntime CPU on this machine, pinned threads, 3 warm-up runs, then per-image latency of
    preprocessing + inference + decoding + NMS (image file decoding excluded).

The split must be one neither model was trained, early-stopped or selected on (for VehiDE: the official
val file, which both reLU and TwinNeurons document as their held-out test).

    python -I training/compare_detectors.py --split <dir with _annotations.coco.json> \
        --model relu=<onnx>@<sha256> --model twinneurons=<onnx>@<sha256> --out <json> [--limit N] [--threads 4]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import det_metrics  # noqa: E402
import yolo_onnx as Y  # noqa: E402

CONF_FLOOR, NMS_IOU, MAX_DETS, FIXED_T = 0.001, 0.7, 100, 0.25
IOU_SWEEP = tuple(round(0.50 + 0.05 * k, 2) for k in range(10))  # COCO 0.50:0.95
Image.MAX_IMAGE_PIXELS = 60_000_000


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _parse_model(spec: str) -> tuple[str, Path, str | None]:
    name, rest = spec.split("=", 1)
    path, _, sha = rest.partition("@")
    return name, Path(path), sha or None


def run(split: Path, specs: list[str], *, limit: int | None = None, threads: int | None = None,
        bootstrap: int = 1000, log=print) -> dict:
    coco = json.loads((split / "_annotations.coco.json").read_text(encoding="utf-8"))
    cats = sorted(coco["categories"], key=lambda c: c["id"])
    names = [c["name"] for c in cats]
    cat_ids = [c["id"] for c in cats]
    by_img: dict[int, list] = {}
    for an in coco["annotations"]:
        by_img.setdefault(an["image_id"], []).append(an)
    images = sorted(coco["images"], key=lambda i: i["id"])[:limit]
    models = {n: Y.YoloOnnx(p, expected_sha256=s, threads=threads) for n, p, s in map(_parse_model, specs)}
    evs = {n: det_metrics.Evaluator(names) for n in models}
    evs_iou = {n: {t: det_metrics.Evaluator(names, iou=t) for t in IOU_SWEEP[1:]} for n in models}
    lat: dict[str, list[float]] = {n: [] for n in models}
    if images:  # warm-up (graph optimisation, allocations) is excluded from the latency numbers
        with Image.open(split / images[0]["file_name"]) as f:
            warm = ImageOps.exif_transpose(f).convert("RGB")
        for m in models.values():
            for _ in range(3):
                m.predict(warm, conf=CONF_FLOOR, iou=NMS_IOU)
    t0 = time.time()
    for k, im in enumerate(images, 1):
        with Image.open(split / im["file_name"]) as f:
            img = ImageOps.exif_transpose(f).convert("RGB")
        anns = by_img.get(im["id"], [])
        gt = [[b[0], b[1], b[0] + b[2], b[1] + b[3]] for b in (x["bbox"] for x in anns)]
        gc = [cat_ids.index(x["category_id"]) for x in anns]
        for n, m in models.items():
            t = time.perf_counter()
            dets, _ = m.predict(img, conf=CONF_FLOOR, iou=NMS_IOU)
            lat[n].append((time.perf_counter() - t) * 1000)
            dets = dets[:MAX_DETS]
            args = (gt, gc, [list(d.box_xyxy) for d in dets], [d.class_id for d in dets], [d.score for d in dets])
            evs[n].add(*args)
            for e in evs_iou[n].values():
                e.add(*args)
        if k % 200 == 0:
            log(f"  {k}/{len(images)} images ({(time.time() - t0) / k:.2f} s/img all models)")
    report = {"protocol": {"split": str(split), "images": len(images), "conf_floor": CONF_FLOOR, "nms_iou": NMS_IOU,
                           "max_dets": MAX_DETS, "fixed_threshold": FIXED_T,
                           "preprocessing": "training/yolo_onnx.py letterbox 640, grey 114, bilinear",
                           "metrics": "training/det_metrics.py (COCO 101-pt AP; AP@50 and mean over IoU 0.50:0.95)", "threads": threads,
                           "annotations_sha256": _sha(split / "_annotations.coco.json")}, "models": {}}
    boots = {}
    for n, ev in evs.items():
        r = ev.report({"t_high": FIXED_T}, n_boot=bootstrap)
        ap_by_iou = {0.5: ap_per_class(ev), **{t: ap_per_class(e) for t, e in evs_iou[n].items()}}
        per_class_5095 = {c: _nanmean([ap_by_iou[t][i] for t in IOU_SWEEP]) for i, c in enumerate(names)}
        report["models"][n] = {
            **models[n].describe(), "map50": r["map50"], "map50_ci95": r["bootstrap_95ci"].get("map50"),
            "map75": _nanmean(ap_by_iou[0.75]), "map50_95": _nanmean([_nanmean(v) for v in ap_by_iou.values()]),
            "ap50_per_class": r["ap50_per_class"], "ap50_95_per_class": per_class_5095,
            "at_0.25": r["at_thresholds"]["t_high"], "ci95_at_0.25": r["bootstrap_95ci"],
            "image_level_damage_recall_at_0.25": r["image_level_damage_recall_at_t_high"],
            "confusion_at_0.25": r["confusion_at_t_high"], "detections_kept": r["detections"],
            "calibration": r["calibration"], "calibration_ece": r["calibration"]["ece"],
            "latency_ms": det_metrics.latency_stats(lat[n])}
        if bootstrap:
            boots[n] = bootstrap_map(ev, bootstrap)
    names_m = list(boots)
    report["paired_map50_difference"] = {
        f"{a}-{b}": {"point": report["models"][a]["map50"] - report["models"][b]["map50"],
                     "ci95": [float(x) for x in np.percentile(np.subtract(boots[a], boots[b]), [2.5, 97.5])],
                     "n": bootstrap}
        for i, a in enumerate(names_m) for b in names_m[i + 1:]}
    return report


def ap_per_class(ev: det_metrics.Evaluator) -> list[float]:
    """AP (101-point) per class at the evaluator's IoU threshold; NaN for classes without ground truth.
    (Kept here, not in det_metrics.py, because the Colab notebook embeds det_metrics.py byte-for-byte.)"""
    img, cls, score, tp, _, gt = ev._arrays()
    return ev._ap_per_class(img, cls, score, tp, gt)


def bootstrap_map(ev: det_metrics.Evaluator, n_boot: int = 1000, seed: int = 0) -> list[float]:
    """Per-replicate mAP over image-bootstrap resamples. Evaluators over the SAME images in the SAME order
    with the same seed draw identical resamples, so replicate-wise differences give a paired CI."""
    img, cls, score, tp, _, gt = ev._arrays()
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_boot):
        mult = np.bincount(rng.integers(0, len(gt), len(gt)), minlength=len(gt))
        a = [x for x in ev._ap_per_class(img, cls, score, tp, gt, mult) if not np.isnan(x)]
        out.append(float(np.mean(a)) if a else 0.0)
    return out


def _nanmean(v) -> float | None:
    a = np.asarray([x for x in v if x is not None], float)
    a = a[~np.isnan(a)]
    return float(a.mean()) if a.size else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", type=Path, required=True)
    ap.add_argument("--model", action="append", required=True, help="name=path.onnx[@sha256]")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--bootstrap", type=int, default=1000)
    a = ap.parse_args(argv)
    report = run(a.split, a.model, limit=a.limit, threads=a.threads, bootstrap=a.bootstrap)
    for n, m in report["models"].items():
        micro = m["at_0.25"]["micro"]
        print(f"{n:12s} mAP50 {m['map50']:.3f} CI {m['map50_ci95']} mAP50-95 {m['map50_95']:.3f} | @0.25 P {micro['precision']:.3f} "
              f"R {micro['recall']:.3f} F1 {micro['f1']:.3f} | p50 {m['latency_ms'].get('p50_ms', 0):.0f} ms")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(report, indent=1, default=float), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
