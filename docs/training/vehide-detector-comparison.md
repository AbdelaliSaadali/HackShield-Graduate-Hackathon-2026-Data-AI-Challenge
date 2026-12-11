# VehiDE damage detectors: reLU YOLO26s vs TwinNeurons YOLO11n

Date: 2026-12-10. Evaluation only: no training, fine-tuning, threshold choice or model selection was done on this
split. **The production image path is unchanged** (SVG analysis; raster photos `unsupported`). Raw results:
`var/external/eval/vehide_test/comparison.json` (sha256 `2959cd71…deab6`, outside Git).

## 1. Data

- Source: Kaggle `hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection` v1, downloaded by the team
  (`archive.zip`, 2,250,947,669 bytes, at the repo root, ignored by `*.zip`). Kaggle lists the licence as
  **Apache-2.0**; the archive itself contains **no README or licence file**, only `image/`, `validation/`,
  `0Train_via_annos.json`, `0Val_via_annos.json`. The images are third-party car photos, so we treat them as
  evaluation material: never committed, never redistributed.
- Extracted: **only** `validation/` (2,324 JPEG) and `0Val_via_annos.json` (sha256 `81895b80…f405`) into
  `var/external/vehide/raw/`. The 11,621 training images were not extracted.
- Test split (`training/vehide_eval_split.py`, original bytes hard-linked, no resize): **2,322 images, 6,029 boxes**.
  2 images are truncated (`24032020_094730image64439.jpg`, `24032020_140438image435324.jpg`) and excluded, as reLU
  and TwinNeurons also did. No EXIF rotations, no unknown classes; 296 boxes clipped to the image, 1 degenerate box
  dropped. COCO annotations sha256 `b7b4a840…7da2`.
- Both teams document this file as their **held-out test**, not used for training, early stopping or model
  selection (reLU `eval/vision/README.md`; TwinNeurons `docs/MODEL_CARD.md` §A.4).

| Class | broken_lamp | missing_part | dent | tear | puncture | scratch | broken_glass |
|---|---|---|---|---|---|---|---|
| Boxes | 458 | 448 | 971 | 963 | 416 | 2,377 | 396 |

## 2. Protocol (identical for both models)

`training/compare_detectors.py` + `training/yolo_onnx.py` + `training/det_metrics.py`: same images in the same
order; letterbox 640, grey 114, bilinear; score floor 0.001, per-class NMS IoU 0.7, top 100 boxes; COCO 101-point
AP with greedy one-to-one matching (pycocotools rule, cross-checked earlier in the Colab notebook; pycocotools is
not installed locally); mAP50-95 = mean over IoU 0.50:0.05:0.95; precision/recall at a **fixed 0.25** threshold set
before any result; 1,000 image-bootstrap resamples (seed 0) with **identical resamples for both models**, so the
difference has a paired CI. CPU: Intel Core i7-9750H (6 cores), ONNX Runtime 1.23.2, 4 threads, 3 warm-up runs;
latency covers preprocessing + inference + decoding + NMS per image (JPEG decoding excluded). The two models ran
interleaved in one process, so they shared the same machine load.

| Model | File (sha256) | Licence in metadata |
|---|---|---|
| reLU YOLO26s, one-to-many head, exported by us in Colab | `vehide_yolo26s_o2m.onnx` (`1ba9eb61…6df3`) | AGPL-3.0 |
| TwinNeurons YOLO11n, as published | `vehide-yolo.onnx` (`592505d7…fe36`) | AGPL-3.0 |

## 3. Results (2,322 images each)

| Metric | reLU YOLO26s | TwinNeurons YOLO11n | Difference (paired 95 % CI) |
|---|---|---|---|
| **mAP50** | **0.496** [0.480, 0.515] | 0.441 [0.426, 0.459] | **+0.055 [+0.044, +0.068]** |
| mAP75 | **0.324** | 0.276 | +0.048 |
| **mAP50-95** | **0.318** | 0.275 | +0.042 |
| Precision @0.25 (micro) | 0.522 [0.507, 0.537] | 0.525 [0.509, 0.541] | ≈ equal |
| **Recall @0.25** (micro) | **0.431** [0.418, 0.446] | 0.334 [0.321, 0.347] | +0.098 |
| F1 @0.25 | **0.472** [0.459, 0.486] | 0.408 [0.395, 0.422] | +0.064 |
| Macro recall @0.25 | **0.517** | 0.428 | +0.089 |
| Class-agnostic P / R @0.25 | 0.557 / **0.460** | 0.567 / 0.360 | |
| Damaged images with ≥ 1 correct box @0.25 | **80.4 %** | 71.6 % | +8.8 pt |
| False positives per image @0.25 | 0.95 | **0.72** | TwinNeurons fewer |
| Calibration error (ECE, detection level) | 0.035 | **0.010** | TwinNeurons better |
| Latency p50 / p95 / p99 (ms) | 127 / 164 / 237 | **70 / 100 / 136** | TwinNeurons ~1.8× faster |

Only the mAP50 difference has a paired CI; the other differences are point estimates (their per-model CIs do not
overlap for recall and F1).

### Per class (AP50 / AP50-95 / P@0.25 / R@0.25)

| Class (n) | reLU YOLO26s | TwinNeurons YOLO11n |
|---|---|---|
| broken_glass (396) | **0.818** / **0.615** / 0.860 / 0.793 | 0.773 / 0.565 / 0.781 / 0.722 |
| missing_part (448) | **0.688** / **0.496** / 0.743 / 0.679 | 0.612 / 0.432 / 0.673 / 0.592 |
| broken_lamp (458) | **0.572** / **0.332** / 0.638 / 0.574 | 0.520 / 0.287 / 0.632 / 0.511 |
| puncture (416) | **0.473** / **0.292** / 0.543 / 0.536 | 0.429 / 0.261 / 0.529 / 0.445 |
| scratch (2,377) | **0.314** / **0.172** / 0.436 / 0.349 | 0.262 / 0.136 / 0.451 / 0.240 |
| tear (963) | **0.313** / **0.178** / 0.441 / 0.350 | 0.252 / 0.138 / 0.404 / 0.250 |
| dent (971) | **0.297** / **0.139** / 0.459 / 0.340 | 0.240 / 0.108 / 0.467 / 0.236 |

reLU has the higher AP50 and AP50-95 on **all 7 classes**. The class ranking is the same for both models.

### Main confusions at 0.25 (reLU; TwinNeurons shows the same pattern)

dent → scratch 36, scratch → dent 19, tear → puncture 26, tear → scratch 26, puncture → tear 20. Missed boxes:
scratch 1,516 / 2,377 (64 %), dent 606 / 971 (62 %), tear 569 / 963 (59 %).

### Reproduction of the teams' own numbers

reLU reported mAP50 0.503 / mAP50-95 0.321 on the same 2,322 images with Ultralytics' evaluator; we get 0.496 /
0.318. The small gap is expected: they resized images to 640 before evaluating, and their evaluator and NMS differ
slightly from ours. TwinNeurons reported 0.438 mAP50; we get 0.441. Both models therefore behave as published.

## 4. Recommendation

**reLU YOLO26s is the better detector** and is the candidate to integrate. It is ahead on every accuracy metric
and every class, and its mAP50 lead (+0.055) is well outside bootstrap noise. It finds damage on 80 % of damaged
photos, against 72 % for TwinNeurons.

Its weaknesses:

1. **Slower:** p50 127 ms against 70 ms, p99 237 ms on this CPU. That is fine for claim intake (one to a few photos)
   but almost twice the cost per photo.
2. **More false positives:** 0.95 wrong boxes per image at 0.25, against 0.72. Its scores are also less calibrated
   (ECE 0.035 against 0.010), so a score of 0.6 means less than "60 % likely correct". Both points matter only if
   the scores drive decisions. In our design they must not: photos only support or contest, they never establish
   coverage.
3. **Thin and low-contrast damage remains weak** (the same for both models): AP50 about 0.30 for dent, tear and
   scratch, with roughly 60 % of those boxes missed at 0.25, and dent↔scratch and tear↔puncture confusions. A missed
   detection must therefore be read as "no support", never as a contradiction, and fine damage types should not
   be relied on.
4. **Domain and licence:** VehiDE is a single photo source (Vietnamese insurance photos). Performance on other
   cameras, lighting or cars is unknown. The model has no "no car / no damage" negatives: every test image is
   damaged, so this test cannot measure false alarms on clean cars. The weights are **AGPL-3.0** (Ultralytics) and
   VehiDE-derived, which must be settled before any production or network use.
5. The 0.25 threshold was fixed in advance and is not optimal for either model. Any operating threshold must be
   chosen on a separate validation set (for example the 10 % of VehiDE train), **never on this test split**.

Production is not changed. Integration would be a separate, approved step: a feature flag for PNG/JPEG only,
SVG unchanged, detections as support-only evidence routed to review, plus the image-isolation tests.
