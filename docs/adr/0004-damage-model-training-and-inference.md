# ADR-0004: Damage-detector training in Colab, CPU ONNX inference, model output is evidence only

Status: accepted for M3.4 (2026-12-10). It implements part of the M3 plan ([archive/plan/02-m3-plan.md](../archive/plan/02-m3-plan.md), D1/D4,
rule R1) and leaves the [design specification V6.1](../architecture/design-specification-v6.1.md) unchanged.

> **Outcome (11 December 2026).** The Colab training run was not completed, so no RF-DETR model exists. The
> inference rules of this ADR (CPU ONNX, hash pinning, output used as evidence only) apply to the third-party
> YOLO26s detector that was integrated instead ([vision-raster-detector.md](../vision-raster-detector.md)).

## Context
Raster damage photos need a trained detector. The development Mac (Intel i7, AMD GPU, macOS 15, Python 3.13) has
no torch wheel and no usable GPU. The owner asked for all PyTorch training to run in their own Google Colab
account, with nothing ML-heavy in the Mac environment, and with no datasets, weights or credentials in git.

## Decisions
1. **Train RF-DETR (Apache-2.0: Nano/Small/Medium only) in Colab** with a generated, self-contained notebook
   (`training/build_notebook.py` → `training/colab/vericlaim_rfdetr_vehide.ipynb`). Ultralytics YOLO is not used
   because it is AGPL-3.0. The PML-1.0 RF-DETR variants are excluded.
2. **Inference = ONNX Runtime on CPU.**
   - Mac pins: `onnxruntime==1.23.2`, `numpy==2.3.5`, `Pillow==13.0.0`. These are the last versions with Intel-Mac
     wheels for Python 3.13.
   - Pre- and post-processing are our own numpy code (`training/rfdetr_onnx.py`), unit-tested against torch's
     bilinear-resize values.
3. **One evaluation path.**
   - Metrics are computed on the exported ONNX model with the same decoder the backend will use, not on the
     PyTorch model.
   - Thresholds are chosen on *valid*; the official VehiDE val file is the held-out *test* split.
   - Our AP@50 is cross-checked against pycocotools.
4. **Two-level compatibility proof.**
   - PyTorch `predict` and our ONNX decoder must agree (in Colab).
   - Colab ORT 1.23.2, in an isolated venv with the Mac pins, writes a parity reference. The Mac re-runs it and must
     match it: raw outputs, detections, version pins and the model hash (`training/validate_onnx.py`,
     `make import-model`).
5. **Disconnection-safe training.**
   - Local disk is used for speed. A background thread mirrors finished files to Drive atomically.
   - On restart, the notebook resumes from the newest full checkpoint.
   - A config lock and the split-manifest hash prevent resuming with different settings or data.
6. **Model output is evidence, never a decision (R1).**
   - A detection is an observation: class, box, `model_score` (an uncalibrated sigmoid, named as such), model id and
     hash.
   - It can make a claim *less* automatic (a contradiction or review state) but can never by itself support
     coverage.
   - The invariant tests in M3.2 enforce this: the decision with CV equals the decision without CV, or is a review
     state.
7. **Supply chain and secrets.**
   - Pinned versions; a hash-checked kit inside the notebook; a hash-verified bundle with zip-slip and size guards.
   - Kaggle credentials only through Colab Secrets, scoped to one block and never printed.
   - Weights, datasets, bundles and `kaggle.json` are gitignored.

## Consequences
- The Mac can run and evaluate models but cannot retrain them. Retraining needs the owner's Colab.
- GPU training is not bit-exact. Reported numbers are tied to the ONNX sha256 and the split manifest hash, not to
  a rerun.
- Until the owner runs the notebook, the backend has no trained raster model. Raster photos stay
  `IMAGE_NOT_ANALYSED`, the M2 behaviour.
