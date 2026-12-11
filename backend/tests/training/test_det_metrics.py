"""Detection metrics: matching, AP@50 (COCO 101-point), thresholds, bootstrap, calibration."""

from __future__ import annotations

import math

import pytest

np = pytest.importorskip("numpy")
import det_metrics as dm  # noqa: E402

NAMES = ["a", "b"]
B = [0, 0, 10, 10]
B2 = [20, 20, 30, 30]


def test_iou():
    assert dm.iou_matrix([B], [B])[0, 0] == 1
    assert dm.iou_matrix([B], [[5, 0, 15, 10]])[0, 0] == pytest.approx(50 / 150)
    assert dm.iou_matrix([], [B]).shape == (0, 1)


def test_match_greedy_by_score_one_to_one_and_class_aware():
    tp, gi = dm.match([B], [0], [B, [1, 1, 10, 10], B], [0, 0, 1], [0.6, 0.9, 0.95])
    assert tp.tolist() == [False, True, False]  # 0.9 takes the gt first; duplicate 0.6 is FP; class 1 is FP
    tpa, _ = dm.match([B], [0], [B], [1], [0.5], class_agnostic=True)
    assert tpa.tolist() == [True]


def test_perfect_and_empty():
    ev = dm.Evaluator(NAMES)
    ev.add([B, B2], [0, 1], [B, B2], [0, 1], [0.9, 0.8])
    r = ev.report({"t_high": 0.5, "t_low": 0.3}, n_boot=20)
    assert r["map50"] == 1.0 and r["at_thresholds"]["t_high"]["micro"]["f1"] == 1.0
    assert r["image_level_damage_recall_at_t_high"] == 1.0
    ev2 = dm.Evaluator(NAMES)
    ev2.add([B], [0], [], [], [])
    assert ev2.report({"t_high": 0.5}, n_boot=0)["map50"] == 0.0


def test_ap_hand_computed():
    # 2 gt; dets sorted: TP(0.9), FP(0.8), TP(0.7) -> precision envelope 1 up to r=.5, 2/3 up to r=1
    ap = dm.ap_101(np.array([0.9, 0.8, 0.7]), np.array([True, False, True]), 2)
    expected = (51 * 1.0 + 50 * (2 / 3)) / 101
    assert ap == pytest.approx(expected)


def brute_ap(scores, tp, n_gt):
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    prec, rec, c_tp = [], [], 0
    for k, i in enumerate(order, 1):
        c_tp += tp[i]
        prec.append(c_tp / k)
        rec.append(c_tp / n_gt)
    total = 0.0
    # Same recall points as pycocotools (np.linspace, compared exactly): e.g. a recall of exactly 0.3
    # does not reach the point 0.30000000000000004. We reproduce that quirk to match published mAPs.
    for r in dm.RECALL_POINTS.tolist():
        cands = [p for p, rr in zip(prec, rec, strict=True) if rr >= r]
        total += max(cands) if cands else 0.0
    return total / 101


def test_ap_matches_brute_force_on_random_data():
    rng = np.random.default_rng(1)
    for _ in range(30):
        n = int(rng.integers(1, 40))
        s = rng.random(n)
        t = rng.random(n) < 0.5
        n_gt = int(t.sum() + rng.integers(0, 5)) or 1
        assert dm.ap_101(s, t, n_gt) == pytest.approx(brute_ap(s.tolist(), t.tolist(), n_gt), abs=1e-9)


def test_bootstrap_weights_equal_duplicated_images():
    """A multiplicity of 2 must give exactly the metrics of adding the same image twice."""
    rng = np.random.default_rng(2)
    imgs = []
    for _ in range(6):
        gt = rng.random((3, 2)) * 50
        gt = np.hstack([gt, gt + 10])
        det = gt + rng.normal(0, 3, gt.shape)
        imgs.append((gt, rng.integers(0, 2, 3), det, rng.integers(0, 2, 3), rng.random(3)))
    ev = dm.Evaluator(NAMES)
    for im in imgs:
        ev.add(*im)
    mult = np.array([2, 0, 1, 1, 3, 1])
    dup = dm.Evaluator(NAMES)
    for k, im in enumerate(imgs):
        for _ in range(mult[k]):
            dup.add(*im)
    a = ev._arrays()
    weighted = ev._ap_per_class(a[0], a[1], a[2], a[3], a[5], mult)
    direct = dup._ap_per_class(*[x for i, x in enumerate(dup._arrays()) if i in (0, 1, 2, 3, 5)])
    for w, d in zip(weighted, direct, strict=True):
        assert (math.isnan(w) and math.isnan(d)) or w == pytest.approx(d)
    m_w = ev._at(*a, 0.3, mult)["micro"]
    m_d = dup._at(*dup._arrays(), 0.3)["micro"]
    assert m_w == pytest.approx(m_d)


def test_thresholds_and_ci():
    rng = np.random.default_rng(3)
    ev = dm.Evaluator(NAMES)
    for _ in range(60):
        gt = np.array([[10, 10, 50, 50]], float)
        good = rng.random() < 0.7
        det = gt if good else np.array([[100, 100, 140, 140]], float)
        ev.add(gt, [0], det, [0], [rng.uniform(0.6, 0.95) if good else rng.uniform(0.05, 0.6)])
    th = ev.choose_thresholds()
    assert 0 < th["t_low"] <= th["t_high"] < 1
    r = ev.report(th, n_boot=200, seed=1)
    lo, hi = r["bootstrap_95ci"]["f1"]
    assert lo <= r["at_thresholds"]["t_high"]["micro"]["f1"] <= hi
    assert ev.report(th, n_boot=50, seed=9)["bootstrap_95ci"] == ev.report(th, n_boot=50, seed=9)["bootstrap_95ci"]


def test_calibration_and_confusion():
    ev = dm.Evaluator(NAMES)
    ev.add([B], [0], [B], [1], [0.9])  # right place, wrong class
    ev.add([B], [1], [B], [1], [0.9])
    cal = ev.calibration()
    assert cal["bins"][-1]["precision"] == 0.5 and cal["ece"] == pytest.approx(0.4)
    conf = ev.confusion(0.5)
    assert conf["matrix"] == [[0, 1], [0, 1]] and conf["missed"] == [0, 0]


def test_latency_stats():
    s = dm.latency_stats([10, 20, 30, 40])
    assert s["n"] == 4 and s["p50_ms"] == 25 and s["max_ms"] == 40
    assert dm.latency_stats([]) == {"n": 0}
