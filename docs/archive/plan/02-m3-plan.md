# M3 plan: real-photo damage detection, evaluation, reviewer dashboard

> **Historical document (superseded).** This plan was written during development on 10 December 2026 and is kept for
> traceability only. Names of other hackathon teams are replaced by neutral labels ("public fork A", …). Its status lines describe the project at that time, not the final state. Current status:
> [docs/progress.md](../../progress.md). References to `architecture.md` now point to
> [docs/architecture/design-specification-v6.1.md](../../architecture/design-specification-v6.1.md).

Original status (10 December 2026): draft awaiting approval. Outcome: the plan was approved. A third-party YOLO26s
detector was integrated behind a flag after a benchmark; the RF-DETR training kit was delivered but the Colab
training run was not performed. Final status: [docs/progress.md](../../progress.md).
Baseline: M2 checkpoint `6fa7608` (local tag `m2-checkpoint`), 301 tests passing.
Architecture references: §6.5 (image/CV extractor), FR-12, FR-14, §18 evaluation, line 1545 (honest labelling).

## 1. Goals and hard rules

| # | Priority (from the approval message) | M3 deliverable |
|---|---|---|
| 1 | Real JPEG/PNG damage detection, VehiDE where licence and hardware permit | ONNX detector trained or benchmarked on VehiDE, run on CPU |
| 2 | Modular CV adapter with confidence, boxes, categories | `DamageModel` protocol + hash-pinned model registry |
| 3 | Image observations in the EvidenceStore | new gateway fields, `image_region` refs, provenance |
| 4 | Safe handling of unsupported images and low confidence | pre-inference checks + three-state output (`detected` / `uncertain` / `not_detected`) |
| 5 | Evaluation: accuracy, precision, recall, F1, latency, cost | `make eval-vision`, reports generated, never typed by hand |
| 6 | Reviewer dashboard if time permits | static page served by the API, no new dependencies |

**Hard rules**, each enforced by a test:
- **R1. Image-model predictions never decide coverage.** CV evidence cannot be the support for any coverage or
  exclusion predicate. It can only add a reliability finding, which can move a claim *towards* human review, never
  towards `covered`, `not_covered` or payment. Invariant test: for every claim, the decision with CV output must be
  either the decision without CV, or a review state.
- **R2.** CV scores are labelled `model_score`, not probability, until they are calibrated on a held-out split
  (architecture line 281). CV findings carry **zero fraud weight**.
- **R3.** Routing is decided by media type. SVG goes through the M2 geometry adapter, unchanged; PNG/JPEG go through
  the CV model. The 4 official cases must stay byte-identical in outcome.
- **R4.** M1/M2 functionality and all 301 tests are preserved. Local only: no remote, no push, no publishing.

## 2. What we found (facts that shape the plan)

**Hardware:** MacBook Pro, Intel i7-9750H (6 cores / 12 threads), 16 GB RAM, AMD Radeon Pro 5300M 4 GB (no CUDA),
macOS 15.7, Python 3.13. 103 GB of disk free.

**Wheels** (checked with `pip install --dry-run --only-binary`, nothing installed):

| Package | macOS x86_64 / cp313 wheel? | Consequence |
|---|---|---|
| `torch` (any version) | **none** | **No local training and no `ultralytics` / `rfdetr` runtime.** Training must run on a cloud GPU notebook. |
| `onnxruntime` 1.23.2 | yes | Local inference on CPU via ONNX |
| `numpy` | latest with a wheel is **2.3.5** (2.4+ has none) | pin `numpy==2.3.5` |
| `pillow` 13.0.0 | yes | decoding, EXIF orientation, decompression-bomb guard |
| `opencv-python-headless` 5.1 | yes | **not needed**: letterbox + NMS in numpy |

**Other teams' CV work** (permission granted; see THIRD_PARTY_NOTICES.md):

| Team | What exists | Measured | Licence of weights | Use |
|---|---|---|---|---|
| public fork E @ `cd35682` | `models/vehide-yolo.onnx` (YOLO11n, 10.7 MB, sha256 `592505d7…` matches their model card); numpy ONNX inference `vision/onnx_yolo.py` (185 lines); VIA→YOLO converter; Kaggle notebook | held-out VehiDE val: **mAP50 0.438**, P 0.544, R 0.430; dents R 0.235, scratches R 0.252; 101.6 ms per image on Colab CPU | **AGPL-3.0** (derived from Ultralytics YOLO11 weights) | **Baseline to beat** (eval only, never committed). Adapt the numpy letterbox/NMS code (upgrade below). |
| Their lesson | A global switch to the photo model broke official case 001: a photo-trained model cannot see SVG markers (correct decisions on dev fell from 100% to 67%) | – | – | Why we route by media type (R3) |
| public fork D | frozen MobileNetV3 + linear head on **ground-truth crops** | damaged/clean crops F1 0.846; 7-class accuracy 0.671 | torchvision (BSD) | **Not a detector:** it scores given boxes, so its numbers are not comparable to ours. Idea only: a crop re-scorer is a later option. |
| public fork C | `evaluation/vehide.py` + `metrics.py`: VIA loader, class-agnostic greedy IoU≥0.5 matching, P/R/F1 | – | – | **Adapt** the VIA loader and matching, then add per-class AP, CIs, calibration |
| public fork A, public fork H | `yolo11n-vehide.pt` (5.2 MB), `vehide_yolo.pt` YOLOv8s (21 MB, mAP50 0.313) | – | AGPL-3.0, and `.pt` needs torch | Not runnable here. Could be exported to ONNX in the cloud notebook and benchmarked |
| public forks B and G | detector-eval script, ONNX YOLO provider, notebooks | – | – | Read for ideas, especially notebook steps |

## 3. Model strategy: decision D1 (needs your approval)

| Option | What | Licence | Effort | Expected quality |
|---|---|---|---|---|
| **A. Benchmark the public fork E ONNX** | import it into `var/models/` (gitignored), hash-pinned | **AGPL-3.0**: fine for local evaluation; shipping it in our repo or serving it through our API would put AGPL obligations on us | 0.5 day, no GPU | mAP50 ≈ 0.44 (their number; we re-measure) |
| **B. Train our own RF-DETR-Nano/Small** on VehiDE in a cloud notebook (Kaggle free T4/P100), export ONNX | **Apache-2.0** code and base weights (verify again at training time); VehiDE Apache-2.0 | notebook 1 day + GPU run 4–8 h, which you start from your account | DETR models usually beat YOLO11n on small, low-contrast damage. Not guaranteed: we decide only on the held-out numbers |
| C. Train our own YOLO11n | as B with Ultralytics | AGPL-3.0 | as B | ≈ A |

**Recommendation: A + B.** A gives an honest baseline in hours. B is the candidate we can ship under a permissive
licence. We select **on the held-out VehiDE split** (mAP50, macro recall, FP per image, latency, memory, licence:
architecture §6.5). The AGPL model is never committed, and is never the default unless you explicitly accept AGPL.
If B does not beat A, we report that honestly and keep A local-only.

**Training needs you** (I can't use your accounts or tokens): accept VehiDE's terms on Kaggle, run the notebook
I prepare ("Save & Run All"), and download the output folder (~30–60 MB: `model.onnx`, `metrics.json`,
`model-card.json`). An import script checks the sha256 and files it.

## 4. Dependencies (decision D4)

New **optional** extra `[vision]`, so `make setup` without it keeps M2 exactly as it is:

| Package | Pin | Why |
|---|---|---|
| `onnxruntime` | `==1.23.2` | CPU inference |
| `numpy` | `==2.3.5` | tensors, NMS (last version with an Intel-Mac wheel) |
| `pillow` | `==13.0.0` | decode, EXIF transpose, `MAX_IMAGE_PIXELS` bomb guard, EXIF/GPS stripping |

Not installed locally: torch, ultralytics, rfdetr, opencv, Transformers, PaddleOCR. The cloud notebook installs its
own (torch, rfdetr, onnx) on the notebook machine only.

## 5. Disk and runtime budget

| Item | Size | Where | In git? |
|---|---|---|---|
| `[vision]` extra in `.venv` | 169 MB measured (onnxruntime 1.23.2, numpy 2.3.5, Pillow 13.0.0; .venv 314 MB total) | `.venv/` | no |
| VehiDE archive (download) | ~2.35 GB | `data/vehide/` | no (already gitignored) |
| VehiDE extracted | ~2.4 GB (archive deleted after extraction) | `data/vehide/` | no |
| Models (A and B) | 10–60 MB each | `var/models/` | no; sha256 pinned in `configs/vision-models.yaml` |
| Eval outputs | < 50 MB | `results/eval/` | no; summary numbers go in docs |
| **Peak / steady** | **~5 GB / ~2.6 GB** | | out of 103 GB free |

Runtime targets (to be measured, not promised): ≤ 400 ms p95 per image for inference on this CPU, ≤ 1 GB RSS in the
vision subprocess, one vision task per claim at a time (architecture §454). Full held-out eval (2 322 images)
≈ 5–15 min on CPU.

## 6. Design

```
PNG/JPEG ─► intake (magic bytes, size) ─► vision subprocess:
              pre-checks: Pillow decode, bomb guard, EXIF transpose, min side 200 px, blank/uniform,
                          corrupt → image_status=low_quality; dup sha256 across claims → quality flag
              model registry: configs/vision-models.yaml (id, version, sha256, licence, classes, thresholds)
                              hash mismatch / missing / timeout → image_status=model_unavailable
              DamageModel.predict → [Detection(category, model_score, bbox_norm)]
              ─► gateway (allowlisted fields) ─► EvidenceStore
SVG ──────► M2 geometry adapter (unchanged)
```

- **Adapter** `extractors/cv/`: a `DamageModel` protocol, `OnnxYolo` and `OnnxDetr` decoders (letterbox and NMS in
  numpy, adapted from public fork E with an attribution header), and `NullModel`. The model file is read and its
  hash checked **before** the sandbox locks down; then no file or network access. ORT threads are capped.
- **Three-state output** per detection and per image: `model_score ≥ t_high` → `detected`;
  `t_low ≤ score < t_high` → `uncertain`; below `t_low` → dropped, but counted. Thresholds are chosen **on the dev
  split only** and stored in the registry.
- **Evidence:** `image_detections` (category, model_score, bbox_norm, `image_region` ref
  `…#bbox=x0,y0,x1,y1`), `image_damage_observation` (`damage_visible`: `true|false|uncertain`, severity from box
  area), `image_status`, `image_quality_flags`, plus model id, version and sha256 in provenance. VehiDE classes map to
  our categories: scratch, dent, tear, missing_part, broken_lamp, broken_glass, puncture.
- **Consistency (not the vision agent; architecture §6.5):** `NO_VISIBLE_DAMAGE` (reliability; already exists),
  `IMAGE_UNCERTAIN` (reliability), `IMAGE_SEVERITY_MISMATCH` (declared severe vs only minor detections:
  reliability). No zone conflict from CV, because VehiDE detects damage types, not car parts. All CV findings have
  fraud weight 0 (R2) and are `ambiguous` at most. Never `material` on their own (R1).
- **Validator:** a new L3 rule, `image_only_support`, rejects a proposal whose coverage or exclusion predicate is
  supported only by image-derived evidence.
- **Privacy:** EXIF (GPS, device) is stripped from what the extractor sees, and is never logged or stored in
  evidence.

## 7. Evaluation framework (`backend/app/eval/`, `make eval-vision`, `make eval`)

- **Splits:** VehiDE official `val` = **held-out test**, never used for training, thresholds or model choice.
  Official `train` → train/dev 90/10 with a fixed seed. The split manifest (image sha256 lists) is sealed and hashed
  before any tuning.
- **Detection:** per-class AP@50, mAP@50, mAP@50-95; P/R/F1 at the operating threshold (IoU ≥ 0.5, greedy
  one-to-one); macro recall; false positives per image; confusion between categories.
- **Image level:** damage present/absent accuracy, P/R/F1. Bootstrap 95% CIs on every headline number.
- **Calibration:** reliability bins + ECE on dev. If uncalibrated, the score stays labelled `model_score`.
- **Latency / cost:** p50/p95 per image, end-to-end per claim, peak RSS, model size; cost =
  CPU-seconds × a configured €/CPU-hour (default documented); training cost = GPU hours used (free tier noted).
- **Pipeline level:** the 4 official cases (unchanged); generated claims with real VehiDE photos + form + estimate:
  automatic-decision precision, review rate, and the R1 invariant over the whole set.
- Every number in docs comes from a generated JSON report (`results/eval/*.json` → `docs/model-card.md`).

## 8. Milestones (each ends with tests green and a local commit)

| # | Milestone | Exit criteria | Est. |
|---|---|---|---|
| M3.0 | Approval; install `[vision]`; VehiDE download (you); split manifest sealed | `make test` 301 green; disk measured; manifest hash committed | 0.5 d |
| M3.1 | CV adapter + registry + pre-checks + sandbox integration, with `NullModel` and a tiny synthetic ONNX test model generated in tests (no real weights in git) | tests: corrupt / tiny / blank / huge / duplicate / unsupported format / hash mismatch / timeout / model missing | 1.5 d |
| M3.2 | Gateway fields, consistency rules, validator `image_only_support`, R1 invariant tests | official 4 unchanged; property test of R1 over generated claims | 1 d |
| M3.3 | Eval framework + baseline A measured on held-out | `results/eval/vision-A.json`, CIs, latency | 1 d |
| M3.4 | Cloud notebook for B (RF-DETR → ONNX) + import script; **you run it**; B measured on the same held-out split | `vision-B.json`; selection table; model card | 1 d + GPU run |
| M3.5 | Pipeline-level eval with real photos; thresholds set on dev; docs (ADR-0004, model card, limitations) | `make eval` reproducible | 1 d |
| M3.6 | *(if time)* Reviewer dashboard: static HTML/JS under `/ui`, calls the same API, boxes drawn over the image, strict CSP, no inline script, token kept in memory | RBAC E2E tests via the API; manual smoke test | 1.5 d |
| M3.7 | Full suite, security review, final M3 report | all M1/M2/M3 tests green | 0.5 d |

## 9. Risks

| Risk | Mitigation |
|---|---|
| B underperforms A, or the training run fails | A remains the measured baseline; report honestly; R1 means a weak model can only add review load |
| AGPL contamination | A never committed or served by default; licence field in the registry; a test refuses to load a model whose licence is not on the allowlist unless `VISION_ALLOW_AGPL=true` (local eval only) |
| Domain gap (VehiDE ≠ customer photos) | R1 + three-state output; perturbation set (blur, JPEG, low light) in eval |
| CPU latency too high | ONNX graph opt, ORT thread tuning, input 512 px if mAP loss is small (measured) |
| No clean-vehicle negatives in VehiDE (FP rate on undamaged cars is unmeasured) | report FP/image on damaged images; **open question Q1** below |
| Dashboard scope creep | last milestone, static page only, no new deps |

## 10. Decisions needed before coding

- **D1 Model:** A (AGPL baseline, local eval only) + B (train our own Apache-2.0 RF-DETR in the cloud). Recommended.
- **D2 Training:** you run the notebook on your Kaggle/Colab account (I prepare it, you click Run).
- **D3 Data:** you download VehiDE (~2.35 GB) into `data/vehide/` after checking its licence.
- **D4 Dependencies:** optional `[vision]` extra: onnxruntime 1.23.2, numpy 2.3.5, pillow 13.0.0.
- **D5 Dashboard:** static page under `/ui`, no new dependencies (vs. Streamlit/React).
- **Q1:** a licensed set of photos of undamaged cars for false-positive measurement. Without one, we report the
  limitation.
