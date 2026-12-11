# RF-DETR training kit for Google Colab

> **Status: training kit only. RF-DETR training was not completed.** The notebook was never run to the end, so no
> RF-DETR model exists and none is used by VeriClaim. The optional damage detector in the application is a
> third-party YOLO26s model ([vision-raster-detector.md](../vision-raster-detector.md)). This kit is the planned
> route to a licence-clean (Apache-2.0) detector.

`training/colab/vericlaim_rfdetr_vehide.ipynb` is designed to train an RF-DETR damage detector on VehiDE in a
Colab account. It evaluates the model on a held-out split, exports it to ONNX, and checks the ONNX file with the
**same ONNX Runtime version the Mac uses**. You then import the result on the Mac with one command.

PyTorch, rfdetr and onnx are installed **only inside the Colab VM**. The Mac `.venv` gets only `onnxruntime==1.23.2`,
`numpy==2.3.5` and `Pillow==13.0.0` (the `[vision]` extra, +169 MB measured). No torch wheel exists for this Mac
(Intel macOS, Python 3.13).

What is tested:
- Everything the kit runs on the Mac side is unit-tested (`backend/tests/training/`): data preparation, metrics,
  ONNX decoding, the validator, the evaluator, the Drive mirror, resume and the import.
- The cells that call the rfdetr library (train, export, `predict`) can only run on Colab and were not run to
  completion. Smoke mode exists to catch problems in about 25 minutes before a full run.

## 1. What you need

| | |
|---|---|
| Google account with Colab | a GPU runtime (T4 is enough). A full run takes ~6–9 h of GPU time, and free Colab usually disconnects before that. The notebook resumes, so several sessions (or Colab Pro) work. |
| Google Drive space | ~3–5 GB in `MyDrive/VeriClaim-M3/`: checkpoints ≈1.7 GB, the prepared-dataset cache ≈1.5 GB, the bundle ≈0.15 GB |
| Kaggle account (recommended) | to download VehiDE inside Colab. You can upload the VehiDE zip to Drive instead. |

## 2. Run it

1. **Open the notebook.** In Colab: *File → Upload notebook* → `training/colab/vericlaim_rfdetr_vehide.ipynb`.
   It is self-contained: the six tested modules are embedded, and their sha256 is checked before use.
2. **Pick a GPU.** *Runtime → Change runtime type → T4 GPU*.
3. **Kaggle access, without pasting a token anywhere.**
   - Create a token on kaggle.com → *Settings* → *API* → *Create New Token*.
   - In Colab's **🔑 Secrets** panel (left sidebar), add `KAGGLE_USERNAME` and `KAGGLE_KEY` and switch on *Notebook
     access*.
   - The notebook reads them only inside the download step. It prints just the mode (`username_key`), never a
     value, and removes them from the environment afterwards.
   - **Alternative:** put the VehiDE zip at `MyDrive/VeriClaim-M3/vehide.zip` and set `DATA_SOURCE = "drive_zip"`.
     The zip is extracted with path-traversal and size checks.
4. **Smoke test.** Keep `MODE = "smoke"` and choose *Runtime → Run all*.
   - Accept Google's own Drive dialog. The notebook never sees your Google credentials.
   - Smoke mode uses 200 images per official file and 1 epoch, and evaluates 100 images per split.
   - It must end with `SMOKE TEST PASSED`.
5. **Full run.** Set `MODE = "full"` and choose *Run all* again.
6. **If Colab disconnects**, reconnect and *Run all* again with the **same settings**. The notebook:
   - restores `runs/<RUN_NAME>/output` from Drive;
   - resumes from the newest full checkpoint (`last.ckpt` / `checkpoint_<epoch>.ckpt`, which restore the optimizer
     and scheduler);
   - skips the download if the prepared dataset is cached on Drive.

   It **refuses** to resume if you changed a training setting (`config.lock.json`) or if the data split changed
   (`split_manifest.sha256`). To change settings, use a new `RUN_NAME`.
7. **Download the bundle** `MyDrive/VeriClaim-M3/exports/<RUN_NAME>.zip` (about 120–150 MB) to the Mac.
8. **Import and check it on the Mac:**

   ```bash
   make import-model BUNDLE=~/Downloads/rfdetr-small-v1.zip
   ```

   What the import does:
   - extracts the zip safely into `var/models/<run_id>/` (gitignored);
   - verifies every file against `bundle_manifest.json`;
   - runs the ONNX Runtime check: pinned versions, model hash, input shape, raw-output and detection parity with
     the Colab reference, latency and memory;
   - writes `results/eval/<run_id>/mac_ort_check.json`.

   Exit code: 0 = PASS, 1 = check failed, 2 = bundle refused.

   To evaluate on the Mac as well (optional, about 15–25 min on CPU for the test split), prepare VehiDE locally
   with `training/vehide_prep.py`, then run `training/evaluate_onnx.py --split <dir>/test --thresholds …`.

## 3. What the notebook does (cells)

| Step | Cell | Notes |
|---|---|---|
| Settings | `MODE`, `RUN_NAME`, `MODEL_SIZE`, `EPOCHS`, … | edit only this cell |
| 1 | GPU check (`nvidia-smi`) | full mode stops without a GPU |
| 2 | pinned install | `rfdetr[train,onnx,loggers]==1.13.1`, `kagglehub==1.0.3`, `pycocotools==2.0.11`, `virtualenv==21.17.2`; asks for a restart if torch changed after import |
| 3 | Drive mount, run folders | |
| 4 | write and hash-check the kit, lock the config | `colab_runtime`, `vehide_prep`, `det_metrics`, `rfdetr_onnx`, `validate_onnx`, `evaluate_onnx` |
| 5 | VehiDE download (version **1**, pinned) | records the sha256 of both annotation files |
| 6 | prepare + validate (see §5) | the split manifest hash is sealed per run |
| 7 | train | local disk `/content/run`; Drive mirror every 60 s (atomic copies; keeps the 2 newest periodic checkpoints, `last.ckpt`, best `.pth`, logs, TensorBoard events) |
| 8 | ONNX export of `checkpoint_best_total.pth` | model card, plus a parity check of PyTorch `predict` against our ONNX decoder on held-out images (warns below 95 % agreement) |
| 9 | isolated venv with the **Mac pins** | `validate_onnx write-reference` (raw outputs and detections for the parity images), then `check` |
| 10 | evaluation through the deployed path | valid split → thresholds; test split → final metrics with frozen thresholds |
| 11 | cross-checks | pycocotools AP@50 and AP@50:95 on the same predictions; PyTorch GPU latency |
| 12 | cost, model card, `run_manifest.json`, `pip_freeze.txt`, `bundle_manifest.json`, zip to Drive | |
| 13 | summary table | |

## 4. Training parameters (defaults)

| Parameter | Value | Why |
|---|---|---|
| Model | RF-DETR **Small**, 512 px, COCO-pretrained | Apache-2.0. Nano (384) and Medium (576) are also allowed; Atto/Femto/Pico/XL/2XL are PML-1.0 and the notebook does not offer them. |
| Epochs | 30, early stopping with patience 8 (the first 2 epochs are not eligible as "best") | RF-DETR guidance for ~10k images |
| Batch | `"auto"` (probes GPU memory) | |
| Learning rate | 1e-4; rfdetr defaults for the backbone LR, warm-up, EMA (on) and AMP (FP16 on T4) | |
| Seed | 42 (rfdetr seed + split seed) | |
| Checkpoints | every epoch (full `.ckpt`), best = `checkpoint_best_total.pth` (EMA or regular, chosen by rfdetr on **valid** mAP) | |
| Images | longest side ≤ 1024 px, JPEG q92, EXIF/GPS removed, EXIF orientation applied first | |

## 5. Dataset provenance and split (no leakage)

- **Source.** Kaggle `hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection`, **version 1**
  (~2.35 GB, Apache-2.0). `dataset_source.json` records the sha256 of `0Train_via_annos.json` and
  `0Val_via_annos.json`.
- **Splits.**
  - **test** = the official *val* file (~2,300 images). It is held out and never used for training, for choosing
    thresholds, or for picking the checkpoint.
  - **valid** = 10 % of the official *train* file (seed 42). It is used for early stopping, best checkpoint and
    thresholds.
  - **train** = the rest.
- **Leakage checks.**
  - Every image is fully decoded (the 16 truncated VehiDE files are reported, not used).
  - Byte-identical files (sha256) and near-duplicates (dHash, distance ≤ 2) of any test image are **removed from
    train**, as are internal duplicates. VehiDE has 5 train images identical to test images.
  - The removals are counted in `dataset_report.json`.
- **Boxes.**
  - Polygons become boxes, which are clipped to the image (1,171 overflow in VehiDE) and scaled with the image.
  - Boxes smaller than 2 px are dropped, and so are images left without a box.
  - Unknown class names are refused.
- **Classes.**

  | id | name | VehiDE label |
  |---|---|---|
  | 1 | broken_lamp | be_den |
  | 2 | missing_part | mat_bo_phan |
  | 3 | dent | mop_lom |
  | 4 | tear | rach |
  | 5 | puncture | thung |
  | 6 | scratch | tray_son |
  | 7 | broken_glass | vo_kinh |

- **Identity of the split.** `split_manifest.tsv` lists every staged image (split, source name, source sha256,
  staged name). Its sha256 identifies the split; it is in the model card and is checked on every resume.

## 6. Metrics produced (`metrics/` in the bundle)

| File | Content |
|---|---|
| `valid.json` | the threshold sweep and the chosen thresholds: `t_high` = best F1, `t_low` = best F2 (recall-weighted, ≤ `t_high`) |
| `test.json` | the main result on the held-out test split, all computed on the exported ONNX model and our numpy pre/post-processing (the code the backend will run). Contents: mAP@50 (COCO 101-point, ≤ 100 detections per image), AP@50 per class, micro and class-agnostic P/R/F1 at both thresholds, per-class P/R/F1 + support, macro recall, false positives per image, image-level damage recall, bootstrap 95 % CIs over images, calibration (ECE), confusion matrix, latency p50/p90/p95/p99 |
| `test_cocoeval.json` | pycocotools AP@50 / AP@50:95 / per-class AP on the same predictions; `difference_vs_ours` should be ≈ 0 |
| `test_predictions.json` | raw COCO-format predictions, for re-analysis |
| `colab_ort_check.json` | the ONNX Runtime 1.23.2 self-check in Colab |
| `pytorch_latency.json` | GPU latency of PyTorch `predict`, for reference only |
| `train_metrics.csv`, TensorBoard events | per-epoch losses and valid mAP (also on Drive) |

**Cost** is in the model card: GPU hours × `COST_GPU_EUR_PER_HOUR` (0 on free Colab), and CPU inference
€/1000 images from the measured p50 latency.

**Comparisons.** A published YOLO11n reports test mAP50 0.438 on its own split. It is AGPL-licensed and its
split is not identical to ours, so treat it as an order of magnitude, not a head-to-head comparison. A published
F1 of 0.846 for a crop classifier is not comparable at all.

## 7. Reproducibility

Recorded with every run:
- the notebook kit version and the sha256 of each embedded module;
- the config fingerprint;
- package pins and a full `pip freeze`;
- the GPU, CUDA and cuDNN versions;
- each Colab session's duration and its resume point;
- the dataset version, the annotation hashes and the split manifest hash;
- the hashes of the best checkpoint and the ONNX file.

**Determinism.**
- Data preparation and the split are deterministic: the same inputs give the same manifest hash, and a test
  checks this.
- GPU training is **not** bit-exact: cuDNN kernels, AMP and the batch size chosen by `"auto"` can differ. Expect small
  run-to-run differences in mAP. For tighter reruns, set a fixed `BATCH_SIZE` and the same GPU type.
- The reported numbers are tied to the ONNX file's sha256. Any machine that runs `evaluate_onnx.py` with the same
  ONNX file, split and pins reproduces them.

## 8. Security

- No password, cookie or token is ever requested, typed into a cell, printed or saved. Kaggle access goes only
  through Colab Secrets (§2.3), and Drive access only through Google's own dialog.
- Nothing from training enters git. `.gitignore` excludes `*.onnx`, `*.pth`, `*.ckpt`, `*.npz`, `*.zip`,
  `kaggle.json`, `data/vehide/*`, `var/` and `results/`.
- A test checks that the notebook has no outputs and no secret-like strings.
- The bundle is integrity-checked before use, and the ONNX hash is verified before ONNX Runtime opens the file.
- The model is **evidence, not a decision** (ADR-0004): it can never support coverage alone.

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| `Kaggle download failed` | Check that both secrets exist and that *Notebook access* is on, or use `drive_zip` |
| `this run directory was created with different settings` | Restore the settings, or use a new `RUN_NAME` |
| `torch was upgraded after being imported` | *Runtime → Restart session*, then *Run all* |
| CUDA out of memory | Set `BATCH_SIZE = 2` or use `MODEL_SIZE = "nano"`. Both changes need a new `RUN_NAME`. |
| PyTorch/ONNX agreement < 95 % | Do not use the model. Send `model_card.json` → `pytorch_onnx_parity` for analysis. |
| Import says `IMPORT REFUSED` | The zip is incomplete or was modified: download it again from Drive |

Regenerate the notebook after editing any `training/*.py` module with `make notebook`. A test fails if the
committed notebook is stale.

## 10. Restoring the canonical notebook in Colab

The canonical notebook is `training/colab/vericlaim_rfdetr_vehide.ipynb`: 34 cells, SHA-256
`bc17d4a6bb1cfe0ecee5632e5f93b9dc6edc4a449aa22b60c5cd3c2e4677bf44` at commit `74dab87`. If the Colab copy has
been emptied or edited, do not retype or paste cells. Restore it exactly:

1. In Colab: **File → Upload notebook**, then select `training/colab/vericlaim_rfdetr_vehide.ipynb` from the repository.
2. Leave cells unchanged. The embedded modules are checked against `KIT_HASHES` when the notebook runs, so an
   edited module stops the run instead of training with untested code.
3. Locally, `pytest backend/tests/training/test_notebook.py` checks that the notebook embeds the repository modules
   byte-for-byte and that `KIT_HASHES` match.

Verified on 2026-12-10: notebook identical to HEAD; all 6 `KIT_HASHES` match `training/*.py`; training tests
pass. The live Colab session had only one empty cell. Inserting 91 KB of hashed code one cell at a time through
the editor bridge was judged too error-prone, so the restore is the upload above.
