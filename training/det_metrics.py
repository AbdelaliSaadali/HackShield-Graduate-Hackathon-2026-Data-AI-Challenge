# Class-agnostic greedy IoU >= 0.5 one-to-one matching and P/R/F1 adapted from
#   ilyas-allali/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge @ cd92011a :
#   backend/extractors/evaluation/metrics.py (idea and scoring rule), used with the author's permission.
# Upgrades: per-class COCO-style matching (score-sorted, greedy, one-to-one) computed ONCE per image and
#   reused for every threshold; AP@50 with COCO's 101-point interpolation (cross-checked against
#   pycocotools in the notebook); per-class P/R/F1; F1- and F2-optimal threshold sweep; confusion
#   matrix; detection-level calibration (reliability bins + ECE); image-bootstrap 95% CIs computed with
#   multiplicity weights (no re-matching); latency percentiles. numpy only.
"""Detection metrics for the VehiDE damage detector. Boxes are pixel xyxy. Classes are 0-based ints."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

IOU = 0.5
RECALL_POINTS = np.linspace(0.0, 1.0, 101)


def iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = np.asarray(a, dtype=np.float64).reshape(-1, 4)
    b = np.asarray(b, dtype=np.float64).reshape(-1, 4)
    if not len(a) or not len(b):
        return np.zeros((len(a), len(b)))
    x0 = np.maximum(a[:, None, 0], b[None, :, 0])
    y0 = np.maximum(a[:, None, 1], b[None, :, 1])
    x1 = np.minimum(a[:, None, 2], b[None, :, 2])
    y1 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x1 - x0, 0, None) * np.clip(y1 - y0, 0, None)
    area_a = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.maximum(area_a[:, None] + area_b[None, :] - inter, 1e-12)


def match(gt_boxes, gt_cls, det_boxes, det_cls, det_scores, iou: float = IOU,
          class_agnostic: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """Greedy one-to-one matching by descending score. Returns (tp flag per det, matched gt index or -1).

    Matching of a detection never depends on lower-scored detections, so one matching serves every
    score threshold and the AP curve."""
    gt_boxes, det_boxes = np.asarray(gt_boxes, float).reshape(-1, 4), np.asarray(det_boxes, float).reshape(-1, 4)
    gt_cls, det_cls = np.asarray(gt_cls, int).reshape(-1), np.asarray(det_cls, int).reshape(-1)
    det_scores = np.asarray(det_scores, float).reshape(-1)
    tp = np.zeros(len(det_boxes), dtype=bool)
    gi = np.full(len(det_boxes), -1)
    if not len(det_boxes) or not len(gt_boxes):
        return tp, gi
    ious = iou_matrix(det_boxes, gt_boxes)
    taken = np.zeros(len(gt_boxes), dtype=bool)
    for d in np.argsort(-det_scores, kind="stable"):
        cand = ious[d].copy()
        cand[taken] = -1
        if not class_agnostic:
            cand[gt_cls != det_cls[d]] = -1
        g = int(np.argmax(cand))
        if cand[g] >= iou:
            tp[d], gi[d], taken[g] = True, g, True
    return tp, gi


def ap_101(scores: np.ndarray, tp: np.ndarray, n_gt: float, weights: np.ndarray | None = None) -> float:
    """COCO 101-point interpolated AP. `weights` repeats detections (bootstrap multiplicity)."""
    if n_gt <= 0:
        return float("nan")
    if not len(scores):
        return 0.0
    order = np.argsort(-scores, kind="stable")
    w = np.ones(len(scores)) if weights is None else weights[order]
    t = tp[order].astype(float) * w
    f = (~tp[order]).astype(float) * w
    ctp, cfp = np.cumsum(t), np.cumsum(f)
    recall = ctp / n_gt
    precision = ctp / np.maximum(ctp + cfp, 1e-12)
    precision = np.maximum.accumulate(precision[::-1])[::-1]  # monotone envelope
    # Exactly pycocotools' rule (searchsorted 'left' on np.linspace points, no epsilon), so our AP@50
    # is comparable with COCOeval's.
    idx = np.searchsorted(recall, RECALL_POINTS, side="left")
    return float(np.mean([precision[i] if i < len(precision) else 0.0 for i in idx]))


def _prf(tp: float, fp: float, fn: float, beta: float = 1.0) -> dict[str, float]:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    b2 = beta * beta
    f = (1 + b2) * p * r / (b2 * p + r) if p + r else 0.0
    return {"precision": p, "recall": r, "f1" if beta == 1 else f"f{beta:g}": f}


@dataclass
class Evaluator:
    class_names: list[str]
    iou: float = IOU
    _img: list[int] = field(default_factory=list)  # per detection
    _cls: list[int] = field(default_factory=list)
    _score: list[float] = field(default_factory=list)
    _tp: list[bool] = field(default_factory=list)
    _tp_agn: list[bool] = field(default_factory=list)
    _gt: list[np.ndarray] = field(default_factory=list)  # per image: gt count per class
    _pairs: list[tuple[int, int, float]] = field(default_factory=list)  # (gt cls, det cls, score) agnostic match

    def add(self, gt_boxes, gt_cls, det_boxes, det_cls, det_scores) -> None:
        k = len(self._gt)
        gt_cls = np.asarray(gt_cls, int).reshape(-1)
        det_cls = np.asarray(det_cls, int).reshape(-1)
        det_scores = np.asarray(det_scores, float).reshape(-1)
        tp, _ = match(gt_boxes, gt_cls, det_boxes, det_cls, det_scores, self.iou)
        tpa, gia = match(gt_boxes, gt_cls, det_boxes, det_cls, det_scores, self.iou, class_agnostic=True)
        self._gt.append(np.bincount(gt_cls, minlength=len(self.class_names))[: len(self.class_names)])
        for i in range(len(det_cls)):
            self._img.append(k)
            self._cls.append(int(det_cls[i]))
            self._score.append(float(det_scores[i]))
            self._tp.append(bool(tp[i]))
            self._tp_agn.append(bool(tpa[i]))
            if gia[i] >= 0:
                self._pairs.append((int(gt_cls[gia[i]]), int(det_cls[i]), float(det_scores[i])))

    # -------------------------------------------------------------- arrays
    def _arrays(self):
        return (np.asarray(self._img, int), np.asarray(self._cls, int), np.asarray(self._score, float),
                np.asarray(self._tp, bool), np.asarray(self._tp_agn, bool),
                np.vstack(self._gt) if self._gt else np.zeros((0, len(self.class_names)), int))

    def _ap_per_class(self, img, cls, score, tp, gt, mult=None) -> list[float]:
        out = []
        for c in range(len(self.class_names)):
            sel = cls == c
            n_gt = float((gt[:, c] * (1 if mult is None else mult)).sum())
            w = None if mult is None else mult[img[sel]].astype(float)
            out.append(ap_101(score[sel], tp[sel], n_gt, w))
        return out

    def _at(self, img, cls, score, tp, tp_agn, gt, t, mult=None) -> dict[str, Any]:
        w = np.ones(len(score)) if mult is None else mult[img].astype(float)
        keep = score >= t
        per_class = {}
        for c, name in enumerate(self.class_names):
            sel = keep & (cls == c)
            n_gt = float((gt[:, c] * (1 if mult is None else mult)).sum())
            ctp = float((w * (sel & tp)).sum())
            per_class[name] = {**_prf(ctp, float((w * (sel & ~tp)).sum()), n_gt - ctp), "support": n_gt}
        n_gt_all = float((gt.sum(1) * (1 if mult is None else mult)).sum())
        ttp = float((w * (keep & tp)).sum())
        atp = float((w * (keep & tp_agn)).sum())
        n_img = float(len(gt) if mult is None else mult.sum())
        return {"threshold": t,
                "micro": _prf(ttp, float((w * (keep & ~tp)).sum()), n_gt_all - ttp),
                "class_agnostic": _prf(atp, float((w * (keep & ~tp_agn)).sum()), n_gt_all - atp),
                "macro_recall": float(np.nanmean([v["recall"] for v in per_class.values() if v["support"]]))
                if n_gt_all else 0.0,
                "false_positives_per_image": float((w * (keep & ~tp_agn)).sum()) / max(n_img, 1.0),
                "per_class": per_class}

    # -------------------------------------------------------------- public
    def sweep(self, thresholds=None) -> list[dict[str, float]]:
        img, cls, score, tp, tpa, gt = self._arrays()
        ts = np.round(np.arange(0.05, 0.951, 0.025), 3) if thresholds is None else thresholds
        rows = []
        for t in ts:
            m = self._at(img, cls, score, tp, tpa, gt, float(t))["micro"]
            p, r = m["precision"], m["recall"]
            f2 = 5 * p * r / (4 * p + r) if p + r else 0.0
            rows.append({"threshold": float(t), "precision": p, "recall": r, "f1": m["f1"], "f2": f2})
        return rows

    def choose_thresholds(self) -> dict[str, float]:
        """t_high = F1-optimal ('detected'); t_low = F2-optimal, capped at t_high ('uncertain' band)."""
        rows = self.sweep()
        hi = max(rows, key=lambda r: (r["f1"], r["threshold"]))
        lo = max((r for r in rows if r["threshold"] <= hi["threshold"]), key=lambda r: (r["f2"], -r["threshold"]))
        return {"t_high": hi["threshold"], "t_low": lo["threshold"], "f1_at_t_high": hi["f1"],
                "f2_at_t_low": lo["f2"]}

    def calibration(self, bins: int = 10, t_min: float = 0.05) -> dict[str, Any]:
        """Detection-level reliability: within each score bin, the fraction of detections that are correct
        (class-aware, IoU >= 0.5). ECE = support-weighted |precision - mean score|."""
        _, _, score, tp, _, _ = self._arrays()
        keep = score >= t_min
        s, y = score[keep], tp[keep]
        edges = np.linspace(t_min, 1.0, bins + 1)
        rows, ece = [], 0.0
        for k in range(bins):
            sel = (s >= edges[k]) & ((s < edges[k + 1]) if k < bins - 1 else (s <= edges[k + 1]))
            if sel.any():
                conf, acc = float(s[sel].mean()), float(y[sel].mean())
                ece += sel.sum() / max(len(s), 1) * abs(acc - conf)
                rows.append({"lo": float(edges[k]), "hi": float(edges[k + 1]), "n": int(sel.sum()),
                             "mean_score": conf, "precision": acc})
        return {"bins": rows, "ece": float(ece), "n_detections": int(len(s)),
                "note": "detection-level; a score is calibrated only if precision tracks mean_score"}

    def confusion(self, t: float) -> dict[str, Any]:
        """Rows = true class, columns = predicted class, for class-agnostic matches with score >= t;
        plus unmatched ground truth ('missed') per class."""
        names = self.class_names
        m = np.zeros((len(names), len(names)), int)
        for g, d, s in self._pairs:
            if s >= t:
                m[g, d] += 1
        _, _, _, _, _, gt = self._arrays()
        return {"labels": names, "matrix": m.tolist(),
                "missed": (gt.sum(0) - m.sum(1)).clip(0).tolist()}

    def report(self, thresholds: dict[str, float], n_boot: int = 1000, seed: int = 0) -> dict[str, Any]:
        img, cls, score, tp, tpa, gt = self._arrays()
        n_img = len(gt)
        ap = self._ap_per_class(img, cls, score, tp, gt)
        valid = [a for a in ap if not math.isnan(a)]
        at = {k: self._at(img, cls, score, tp, tpa, gt, v) for k, v in thresholds.items() if k.startswith("t_")}
        # image-level: an image with damage is 'found' if any detection >= t_high matches anything in it
        hit = np.zeros(n_img, bool)
        t_hi = thresholds["t_high"]
        np.logical_or.at(hit, img[(score >= t_hi) & tpa], True)
        has_gt = gt.sum(1) > 0
        rng = np.random.default_rng(seed)
        boot = {"map50": [], "precision": [], "recall": [], "f1": []}
        for _ in range(n_boot):
            mult = np.bincount(rng.integers(0, n_img, n_img), minlength=n_img)
            a = [x for x in self._ap_per_class(img, cls, score, tp, gt, mult) if not math.isnan(x)]
            boot["map50"].append(float(np.mean(a)) if a else 0.0)
            m = self._at(img, cls, score, tp, tpa, gt, t_hi, mult)["micro"]
            for k in ("precision", "recall", "f1"):
                boot[k].append(m[k])
        ci = {k: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))] for k, v in boot.items()} \
            if n_boot else {}
        return {
            "images": int(n_img), "ground_truth_boxes": int(gt.sum()), "detections": int(len(score)),
            "iou_threshold": self.iou,
            "map50": float(np.mean(valid)) if valid else 0.0,
            "ap50_per_class": dict(zip(self.class_names, [None if math.isnan(a) else a for a in ap], strict=True)),
            "at_thresholds": at,
            "image_level_damage_recall_at_t_high": float(hit[has_gt].mean()) if has_gt.any() else None,
            "bootstrap_95ci": {"n": n_boot, "seed": seed, **ci},
            "calibration": self.calibration(),
            "confusion_at_t_high": self.confusion(t_hi),
        }


def latency_stats(ms: list[float]) -> dict[str, float]:
    a = np.asarray(ms, float)
    if not len(a):
        return {"n": 0}
    return {"n": int(len(a)), "mean_ms": float(a.mean()), "p50_ms": float(np.percentile(a, 50)),
            "p90_ms": float(np.percentile(a, 90)), "p95_ms": float(np.percentile(a, 95)),
            "p99_ms": float(np.percentile(a, 99)), "max_ms": float(a.max())}
