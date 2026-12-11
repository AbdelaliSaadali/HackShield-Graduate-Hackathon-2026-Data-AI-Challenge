"""Generate training/colab/vericlaim_rfdetr_vehide.ipynb from the tested modules in training/.

The notebook is self-contained (you upload one file to Colab): each module is embedded byte-for-byte with
%%writefile and its sha256 is checked before use. Regenerate after editing a module:

    .venv/bin/python training/build_notebook.py
A test fails if the committed notebook is stale.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "colab" / "vericlaim_rfdetr_vehide.ipynb"
MODULES = ["colab_runtime.py", "vehide_prep.py", "det_metrics.py", "rfdetr_onnx.py", "validate_onnx.py",
           "evaluate_onnx.py"]
KIT_VERSION = "m3-colab-1.0.0"
PINS = {"rfdetr": "1.13.1", "kagglehub": "1.0.3", "pycocotools": "2.0.11", "virtualenv": "21.17.2",
        "onnxruntime": "1.23.2", "numpy": "2.3.5", "Pillow": "13.0.0"}


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


def norm_hash(text: str) -> str:
    """sha256 of the text with exactly one trailing newline (notebook editors may drop it)."""
    return hashlib.sha256((text.rstrip("\n") + "\n").encode("utf-8")).hexdigest()


def kit_hashes() -> dict[str, str]:
    return {m: norm_hash((HERE / m).read_text(encoding="utf-8")) for m in MODULES}


INTRO = """
# VeriClaim M3: train RF-DETR on VehiDE (Google Colab)

Trains **our own** vehicle-damage detector, evaluates it on a held-out split, exports it to ONNX and checks it
with the **same ONNX Runtime version as the Mac** (`onnxruntime==1.23.2`). Nothing here runs on the Mac.

| | |
|---|---|
| Model | RF-DETR **Small** (512 px) by default; Nano/Small/Medium are Apache-2.0 (Atto/Femto/Pico/XL/2XL are PML 1.0 and refused) |
| Data | VehiDE (Kaggle, Apache-2.0), version 1, downloaded into this Colab VM only |
| Split | official *val* file = **held-out test** (never used to train, choose thresholds or pick the model); 10% of official *train* = valid (seed 42) |
| Survives disconnects | checkpoints + logs mirrored to Google Drive every minute; re-run all cells to resume |
| Time (T4) | smoke test ~25 min; full run ~6-9 h training + ~1 h CPU evaluation |
| Drive space | ~3-5 GB (`MyDrive/VeriClaim-M3/`) |

## How to run
1. **Runtime → Change runtime type → T4 GPU** (or better).
2. Optional but recommended: in the **🔑 Secrets** panel (left sidebar) add `KAGGLE_USERNAME` and `KAGGLE_KEY`
   (from kaggle.com → Settings → API → *Create New Token*) and enable *Notebook access*. They are read only
   inside the download step, never printed, never saved. (Alternative: upload the VehiDE zip to your Drive and set
   `DATA_SOURCE = "drive_zip"`.)
3. Leave `MODE = "smoke"` and choose **Runtime → Run all**. Approve the Google Drive pop-up (Google's own
   dialog; this notebook never sees your Google credentials). Check that the last cell says `SMOKE TEST PASSED`.
4. Set `MODE = "full"`, **Run all** again. If Colab disconnects, reconnect and **Run all** again: it resumes from
   the newest checkpoint on Drive (it refuses to resume if you changed training settings).
5. Download `MyDrive/VeriClaim-M3/exports/<run>.zip` and on the Mac run
   `.venv/bin/python training/import_bundle.py ~/Downloads/<run>.zip`.

**Never** paste a token into a cell, and do not commit the dataset, the zip, weights or checkpoints to git.
"""


def build() -> dict:
    h = kit_hashes()
    cells = [md(INTRO), code(f'''
# ==== Settings: edit here only ===============================================================
MODE = "smoke"                 # "smoke" (200 images, 1 epoch, every step) first, then "full"
RUN_NAME = "rfdetr-small-v1"   # same name = resume that run; new name = new run
MODEL_SIZE = "small"           # "nano" (384 px) | "small" (512 px) | "medium" (576 px)
EPOCHS = 30                    # VehiDE has ~10k training images: RF-DETR docs recommend 20-30 epochs
EARLY_STOPPING_PATIENCE = 8
BATCH_SIZE = "auto"            # probes GPU memory (CUDA only)
LR = 1e-4
SEED = 42
VAL_FRACTION = 0.10
MAX_SIDE = 1024                # images are downscaled once (boxes scaled with them)
DATA_SOURCE = "kaggle"         # "kaggle" (Colab Secrets) | "drive_zip"
DRIVE_ZIP_PATH = "/content/drive/MyDrive/VeriClaim-M3/vehide.zip"
CACHE_DATASET_ON_DRIVE = True  # ~1.5 GB; makes resuming after a disconnect much faster
PARITY_IMAGES = 20
COST_GPU_EUR_PER_HOUR = 0.0    # free Colab = 0; set your plan's price to get a cost figure
COST_CPU_EUR_PER_HOUR = 0.04   # one cloud vCPU-hour, for the per-1000-images inference cost
# ==== Fixed (provenance) ======================================================================
KIT_VERSION = "{KIT_VERSION}"
PINS = {json.dumps(PINS)}
KIT_HASHES = {json.dumps(h, indent=1)}
VEHIDE_HANDLE = "hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection"
VEHIDE_VERSION = 1
SMOKE = MODE == "smoke"
if SMOKE:
    RUN_NAME, EPOCHS, PARITY_IMAGES = RUN_NAME + "-smoke", 1, 5
LIMIT = 200 if SMOKE else None       # images per official annotation file (smoke only)
EVAL_LIMIT = 100 if SMOKE else None  # images evaluated per split (smoke only)
assert MODE in ("smoke", "full") and MODEL_SIZE in ("nano", "small", "medium")
print(f"MODE={{MODE}} RUN_NAME={{RUN_NAME}} MODEL=rfdetr-{{MODEL_SIZE}} EPOCHS={{EPOCHS}}")
'''), md("## 1. GPU"), code('''
import json
import os
import shutil
import subprocess
import sys
import time

out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                     capture_output=True, text=True)
GPU = out.stdout.strip()
if not GPU:
    msg = "No GPU. Runtime -> Change runtime type -> T4 GPU, then Run all again."
    if not SMOKE:
        raise SystemExit(msg)
    print("WARNING:", msg, "(the smoke test continues on CPU, slowly)")
else:
    print("GPU:", GPU)
print("CPU cores:", os.cpu_count())
'''), md("## 2. Install pinned training dependencies (Colab only)"), code('''
import importlib.metadata as md
def _v(p):
    try:
        return md.version(p)
    except md.PackageNotFoundError:
        return None
torch_before = _v("torch")
subprocess.run([sys.executable, "-m", "pip", "install", "-q",
                f"rfdetr[train,onnx,loggers]=={PINS['rfdetr']}", f"kagglehub=={PINS['kagglehub']}",
                f"pycocotools=={PINS['pycocotools']}", f"virtualenv=={PINS['virtualenv']}"], check=True)
print("torch", torch_before, "->", _v("torch"), "| rfdetr", _v("rfdetr"), "| onnx", _v("onnx"))
if torch_before and torch_before != _v("torch") and "torch" in sys.modules:
    raise SystemExit("torch was upgraded after being imported: Runtime -> Restart session, then Run all.")
'''), md("## 3. Google Drive (checkpoints survive disconnects)"), code('''
from pathlib import Path
from google.colab import drive
drive.mount("/content/drive")  # Google's own consent dialog; no credential passes through this notebook
DRIVE = Path("/content/drive/MyDrive/VeriClaim-M3")
RUN_DRIVE = DRIVE / "runs" / RUN_NAME
LOCAL_RUN = Path("/content/run") / RUN_NAME
KIT = Path("/content/vericlaim")
DATA = Path("/content/vehide_coco")
EXPORT = Path("/content/export") / RUN_NAME
for p in (RUN_DRIVE, LOCAL_RUN, KIT, EXPORT, DRIVE / "exports", DRIVE / "cache"):
    p.mkdir(parents=True, exist_ok=True)
print("Drive run dir:", RUN_DRIVE)
'''), md("## 4. VeriClaim kit (embedded, tested modules; integrity-checked)")]
    for m in MODULES:
        cells.append(code(f"%%writefile /content/vericlaim/{m}\n" + (HERE / m).read_text(encoding="utf-8")))
    cells += [code('''
import hashlib
import importlib

def _h(t): return hashlib.sha256((t.rstrip("\\n") + "\\n").encode("utf-8")).hexdigest()
bad = [m for m, h in KIT_HASHES.items() if _h((KIT / m).read_text(encoding="utf-8")) != h]
if bad:
    raise SystemExit(f"Embedded module(s) edited in this notebook: {bad}. Re-download the notebook from the repo.")
sys.path.insert(0, str(KIT))
import colab_runtime as cr  # noqa: E402 - the kit directory was just added to sys.path
import det_metrics  # noqa: E402
import rfdetr_onnx  # noqa: E402
import vehide_prep  # noqa: E402

for mod in (cr, vehide_prep, det_metrics, rfdetr_onnx):
    importlib.reload(mod)
CONFIG = {k: globals()[k] for k in ("MODE", "MODEL_SIZE", "EPOCHS", "EARLY_STOPPING_PATIENCE", "BATCH_SIZE", "LR",
          "SEED", "VAL_FRACTION", "MAX_SIDE", "LIMIT", "KIT_VERSION", "VEHIDE_VERSION")}
CONFIG["pins"], CONFIG["kit_hashes"] = PINS, KIT_HASHES
FINGERPRINT = cr.lock_config(RUN_DRIVE / "config.lock.json", CONFIG)
print("kit OK, config fingerprint", FINGERPRINT[:16])
'''), md("## 5. Download VehiDE into this VM"), code('''
CACHE = DRIVE / "cache" / f"vehide_coco_{FINGERPRINT[:12]}.tar"
RAW = None
if CACHE_DATASET_ON_DRIVE and CACHE.exists() and (RUN_DRIVE / "dataset_source.json").exists():
    SOURCE = json.loads((RUN_DRIVE / "dataset_source.json").read_text())
    print("prepared dataset is cached on Drive: download skipped")
elif DATA_SOURCE == "kaggle":
    import kagglehub
    with cr.kaggle_credentials() as mode:
        print("Kaggle credentials from Colab Secrets:", mode)  # prints only 'username_key' / 'api_token' / 'none'
        try:
            RAW = Path(kagglehub.dataset_download(f"{VEHIDE_HANDLE}/versions/{VEHIDE_VERSION}"))
        except Exception as exc:
            raise SystemExit(f"Kaggle download failed ({type(exc).__name__}). Add KAGGLE_USERNAME and KAGGLE_KEY "
                             "in the Secrets panel with notebook access, or use DATA_SOURCE='drive_zip'.") from None
elif DATA_SOURCE == "drive_zip":
    RAW = Path("/content/vehide_raw")
    if not RAW.exists():
        print("extracted files:", cr.safe_extract_zip(DRIVE_ZIP_PATH, RAW))
else:
    raise SystemExit("DATA_SOURCE must be 'kaggle' or 'drive_zip'")
if RAW is not None:
    ANN = vehide_prep.find_annotation_files(RAW)
    SOURCE = {"source": DATA_SOURCE, "handle": VEHIDE_HANDLE, "version": VEHIDE_VERSION, "license": "Apache-2.0",
              "annotation_files": {k: {"name": v.name, "sha256": cr.sha256_file(v)} for k, v in ANN.items()},
              "images_found": sum(1 for _ in RAW.rglob("*.jpg")) + sum(1 for _ in RAW.rglob("*.png"))}
    cr.write_json(RUN_DRIVE / "dataset_source.json", SOURCE)
print(json.dumps(SOURCE, indent=1))
'''), md("## 6. Prepare + validate the dataset (sealed split)"), code('''
params = dict(val_fraction=VAL_FRACTION, seed=SEED, max_side=MAX_SIDE, limit=LIMIT)
cache = CACHE
sealed = RUN_DRIVE / "split_manifest.sha256"
if not (DATA / "dataset_report.json").exists():
    if CACHE_DATASET_ON_DRIVE and cache.exists():
        print("restoring prepared dataset from Drive cache ...")
        cr.untar(cache, DATA)
    else:
        if RAW is None:
            raise SystemExit("no dataset: set DATA_SOURCE and re-run step 5")
        print("preparing (full decode of every image, leakage checks) ...")
        vehide_prep.prepare(RAW, DATA, workers=os.cpu_count(), **params)
        if CACHE_DATASET_ON_DRIVE:
            cr.tar_dir(DATA, cache)
REPORT = json.loads((DATA / "dataset_report.json").read_text())
problems = vehide_prep.validate(DATA)
if problems:
    raise SystemExit("dataset validation failed: " + "; ".join(problems[:10]))
if sealed.exists() and sealed.read_text().strip() != REPORT["split_manifest_sha256"]:
    raise SystemExit("the split differs from the one this run started with: refusing to resume on other data")
sealed.write_text(REPORT["split_manifest_sha256"])
shutil.copy(DATA / "dataset_report.json", RUN_DRIVE / "dataset_report.json")
shutil.copy(DATA / "split_manifest.tsv", RUN_DRIVE / "split_manifest.tsv")
print(json.dumps({"splits": REPORT["splits"], "removed": REPORT["removed"],
                  "unreadable": len(REPORT["unreadable_images"]), "manifest": REPORT["split_manifest_sha256"]}, indent=1))
'''), md("## 7. Train (resumes automatically; mirrored to Drive)"), code('''
from rfdetr import RFDETRNano, RFDETRSmall, RFDETRMedium
MODEL_CLS = {"nano": RFDETRNano, "small": RFDETRSmall, "medium": RFDETRMedium}[MODEL_SIZE]
done = RUN_DRIVE / "TRAINING_DONE.json"
if done.exists():
    print("training already finished:", json.loads(done.read_text()))
    cr.restore(RUN_DRIVE / "output", LOCAL_RUN)
else:
    print("restored files from Drive:", cr.restore(RUN_DRIVE / "output", LOCAL_RUN))
    resume = cr.find_resume_checkpoint(LOCAL_RUN)
    print("resuming from:", resume or "(fresh start)")
    mirror = cr.DriveMirror(LOCAL_RUN, RUN_DRIVE / "output", interval=60, settle=15, keep_ckpts=2).start()
    t0 = time.time()
    try:
        model = MODEL_CLS()
        kwargs = dict(dataset_dir=str(DATA), output_dir=str(LOCAL_RUN), epochs=EPOCHS, batch_size=BATCH_SIZE,
                      lr=LR, seed=SEED, early_stopping=True, early_stopping_patience=EARLY_STOPPING_PATIENCE,
                      skip_best_epochs=0 if SMOKE else 2, checkpoint_interval=1, log_per_class_metrics=True,
                      tensorboard=True)
        if resume:
            kwargs["resume"] = str(resume)
        model.train(**kwargs)
    finally:
        mirror.stop()
        sessions_f = RUN_DRIVE / "sessions.json"
        sessions = json.loads(sessions_f.read_text()) if sessions_f.exists() else []
        sessions.append({"start": t0, "seconds": round(time.time() - t0, 1), "gpu": GPU, "resumed_from":
                         resume.name if resume else None})
        cr.write_json(sessions_f, sessions)
        print("mirrored:", len(mirror.copied), "files; mirror errors:", mirror.errors[-3:])
    best = LOCAL_RUN / "checkpoint_best_total.pth"
    cr.write_json(done, {"best_checkpoint": best.name, "sha256": cr.sha256_file(best), "finished": time.time()})
'''), md("## 8. Export the best checkpoint to ONNX + PyTorch/ONNX parity"), code('''
import random

best = LOCAL_RUN / "checkpoint_best_total.pth"
best_model = MODEL_CLS(pretrain_weights=str(best))
onnx_path = EXPORT / "model.onnx"
if not onnx_path.exists():
    tmp_export = EXPORT / "_export"
    best_model.export(output_dir=str(tmp_export))
    produced = sorted(tmp_export.rglob("*.onnx"))
    if len(produced) != 1:
        raise SystemExit(f"expected one .onnx from export(), found {[p.name for p in produced]}")
    os.replace(produced[0], onnx_path)
    shutil.rmtree(tmp_export, ignore_errors=True)
test_coco = json.loads((DATA / "test" / "_annotations.coco.json").read_text())
CLASS_NAMES = [c["name"] for c in sorted(test_coco["categories"], key=lambda c: c["id"])]
import onnx  # noqa: E402 - installed by step 2

om = onnx.load(str(onnx_path), load_external_data=False)
CARD = {"run_id": RUN_NAME, "kit_version": KIT_VERSION, "architecture": f"rfdetr-{MODEL_SIZE}",
        "license": "Apache-2.0 (RF-DETR code and base weights; fine-tuned on VehiDE, Apache-2.0)",
        "onnx_sha256": cr.sha256_file(onnx_path), "onnx_bytes": onnx_path.stat().st_size,
        "opset": max(o.version for o in om.opset_import if o.domain in ("", "ai.onnx")),
        "resolution": [d.dim_value for d in om.graph.input[0].type.tensor_type.shape.dim][2:],
        "class_names": CLASS_NAMES, "rfdetr_class_names": getattr(best_model, "class_names", None),
        "decode": {"background_slot": -1, "num_select": 300, "preprocess": "RGB, bilinear resize (no antialias),"
                   " ImageNet mean/std, NCHW float32", "score": "per-class sigmoid (not a probability)"},
        "best_checkpoint_sha256": cr.sha256_file(best), "training_config_fingerprint": FINGERPRINT}
cr.write_json(EXPORT / "model_card.json", CARD)
# PyTorch (rfdetr.predict) vs our ONNX decoder on held-out images: same classes, boxes and scores?
rng = random.Random(SEED)
sample = rng.sample(test_coco["images"], min(PARITY_IMAGES, len(test_coco["images"])))
(EXPORT / "parity" / "images").mkdir(parents=True, exist_ok=True)
det = rfdetr_onnx.RFDETROnnx(onnx_path, background_slot=-1)
agree = total = 0
offsets = {0: 0, 1: 0}
for im in sample:
    src = DATA / "test" / im["file_name"]
    shutil.copy(src, EXPORT / "parity" / "images" / im["file_name"])
    img = rfdetr_onnx.load_image(src)
    pt = best_model.predict(img, threshold=0.3)
    ox, _ = det.predict(img, min_score=0.25)
    for box, cid, conf in zip(pt.xyxy, pt.class_id, pt.confidence, strict=True):
        total += 1
        for off in offsets:
            if any(o.class_id + off == int(cid) and abs(o.score - float(conf)) <= 0.02 and
                   det_metrics.iou_matrix([box], [[o.x0, o.y0, o.x1, o.y1]])[0, 0] >= 0.9 for o in ox):
                offsets[off] += 1
off = max(offsets, key=offsets.get)
PARITY = {"pytorch_detections": total, "matched_by_onnx": offsets[off], "class_id_offset": off,
          "agreement": offsets[off] / total if total else None}
CARD["pytorch_onnx_parity"] = PARITY
cr.write_json(EXPORT / "model_card.json", CARD)
print(json.dumps(PARITY))
if total and PARITY["agreement"] < 0.95:
    print("WARNING: PyTorch and ONNX disagree on more than 5% of detections - inspect before using this model")
'''), md("## 9. Same ONNX Runtime as the Mac (isolated venv): reference + self-check"), code('''
VENV = Path("/content/ortvenv")
VPY = VENV / "bin" / "python"
if not VPY.exists():
    subprocess.run([sys.executable, "-m", "virtualenv", "-q", str(VENV)], check=True)
    subprocess.run([str(VPY), "-m", "pip", "install", "-q", f"onnxruntime=={PINS['onnxruntime']}",
                    f"numpy=={PINS['numpy']}", f"Pillow=={PINS['Pillow']}"], check=True)
def kit(*args, check=True):
    """Run a kit script in the pinned venv, streaming its output."""
    p = subprocess.Popen([str(VPY), *map(str, args)], cwd=KIT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True)
    for line in p.stdout:
        print(line, end="")
    if p.wait() and check:
        raise SystemExit(f"{args[0]} failed")
kit("validate_onnx.py", "write-reference", "--bundle", EXPORT)
kit("validate_onnx.py", "check", "--bundle", EXPORT, "--runs", 20, "--out", EXPORT / "metrics" / "colab_ort_check.json")
'''), md("## 10. Evaluate the exported model (deployed path, CPU): valid → thresholds, test → final metrics"), code('''
M = EXPORT / "metrics"
lim = ["--limit", EVAL_LIMIT] if EVAL_LIMIT else []
boot = ["--bootstrap", 100 if SMOKE else 1000]
kit("evaluate_onnx.py", "--bundle", EXPORT, "--split", DATA / "valid", "--choose-thresholds",
    "--out", M / "valid.json", *lim, *boot)
kit("evaluate_onnx.py", "--bundle", EXPORT, "--split", DATA / "test", "--thresholds", M / "valid.json",
    "--out", M / "test.json", "--predictions", M / "test_predictions.json", *lim, *boot)
'''), md("## 11. Cross-check AP@50 with pycocotools + PyTorch GPU latency"), code('''
from pycocotools.coco import COCO
from pycocotools.cocoeval import COCOeval
import numpy as np
TEST = json.loads((M / "test.json").read_text())
gt = COCO(str(DATA / "test" / "_annotations.coco.json"))
ids = sorted(gt.getImgIds())[:EVAL_LIMIT] if EVAL_LIMIT else sorted(gt.getImgIds())
preds = json.loads((M / "test_predictions.json").read_text())
E = COCOeval(gt, gt.loadRes(preds), "bbox") if preds else None
if E:
    E.params.imgIds = ids
    E.evaluate()
    E.accumulate()
    E.summarize()
    prec = E.eval["precision"][0, :, :, 0, 2]  # IoU=.50, all recall points, every class, area=all, maxDets=100
    per_class = {gt.cats[c]["name"]: float(np.mean(prec[:, k][prec[:, k] > -1])) if (prec[:, k] > -1).any() else None
                 for k, c in enumerate(E.params.catIds)}
    COCO_X = {"map50": float(E.stats[1]), "map50_95": float(E.stats[0]), "ap50_per_class": per_class,
              "difference_vs_ours": abs(float(E.stats[1]) - TEST["map50"])}
else:
    COCO_X = {"map50": 0.0, "note": "no predictions"}
cr.write_json(M / "test_cocoeval.json", COCO_X)
print("pycocotools mAP50", round(COCO_X["map50"], 4), "ours", round(TEST["map50"], 4))
# PyTorch on the GPU, for reference (the Mac runs ONNX on CPU)
imgs = [rfdetr_onnx.load_image(DATA / "test" / gt.imgs[i]["file_name"]) for i in ids[:50]]
for im in imgs[:5]:
    best_model.predict(im, threshold=0.3)
lat = []
for im in imgs:
    t = time.perf_counter()
    best_model.predict(im, threshold=0.3)
    lat.append((time.perf_counter() - t) * 1e3)
GPU_LAT = det_metrics.latency_stats(lat)
cr.write_json(M / "pytorch_latency.json", {"device": GPU or "cpu", **GPU_LAT})
print("PyTorch predict latency:", {k: round(v, 1) for k, v in GPU_LAT.items() if k != "n"})
'''), md("## 12. Cost, model card, run manifest, bundle"), code('''
import platform
import zipfile

sessions = json.loads((RUN_DRIVE / "sessions.json").read_text()) if (RUN_DRIVE / "sessions.json").exists() else []
gpu_hours = sum(s["seconds"] for s in sessions) / 3600
cpu_p50 = TEST["latency_ms"]["total_ms"].get("p50_ms", 0.0)
COST = {"training_gpu_hours": round(gpu_hours, 2), "training_cost_eur": round(gpu_hours * COST_GPU_EUR_PER_HOUR, 2),
        "gpu_eur_per_hour_assumed": COST_GPU_EUR_PER_HOUR,
        "cpu_inference_eur_per_1000_images": round(cpu_p50 / 1000 / 3600 * COST_CPU_EUR_PER_HOUR * 1000, 4),
        "cpu_eur_per_hour_assumed": COST_CPU_EUR_PER_HOUR, "cpu_latency_basis": "Colab CPU p50 (see test.json)"}
VALID = json.loads((M / "valid.json").read_text())
CARD.update({"thresholds": VALID["thresholds"], "metrics_test": {
    "map50": TEST["map50"], "map50_pycocotools": COCO_X.get("map50"), "map50_95_pycocotools": COCO_X.get("map50_95"),
    "at_t_high": TEST["at_thresholds"]["t_high"]["micro"], "ci95": TEST["bootstrap_95ci"],
    "ap50_per_class": TEST["ap50_per_class"], "ece": TEST["calibration"]["ece"]},
    "dataset": {**SOURCE, "split_manifest_sha256": REPORT["split_manifest_sha256"], "splits": REPORT["splits"],
                "removed": REPORT["removed"], "unreadable": len(REPORT["unreadable_images"])},
    "training": {**{k: CONFIG[k] for k in ("EPOCHS", "EARLY_STOPPING_PATIENCE", "BATCH_SIZE", "LR", "SEED")},
                 "sessions": len(sessions), "gpu": GPU}, "cost": COST,
    "intended_use": "Evidence for a human or a rule: damage type + box + model_score. Never decides coverage.",
    "not_for": ["deciding coverage or payment alone", "fraud conclusions", "car-part identification",
                "repair cost", "identifying people, plates or places"]})
cr.write_json(EXPORT / "model_card.json", CARD)
for f in ("metrics.csv", "training_config.json"):
    for p in LOCAL_RUN.rglob(f):
        shutil.copy(p, EXPORT / "metrics" / f"train_{p.name}")
shutil.copy(DATA / "dataset_report.json", EXPORT / "dataset_report.json")
shutil.copy(DATA / "split_manifest.tsv", EXPORT / "split_manifest.tsv")
cr.pip_freeze(EXPORT / "pip_freeze.txt")
cr.write_json(EXPORT / "run_manifest.json", {"run": RUN_NAME, "mode": MODE, "kit_version": KIT_VERSION,
    "kit_hashes": KIT_HASHES, "config": CONFIG, "config_fingerprint": FINGERPRINT, "environment": cr.environment(),
    "sessions": sessions, "notebook_python": platform.python_version()})
files = sorted(p for p in EXPORT.rglob("*") if p.is_file() and p.name != "bundle_manifest.json")
cr.write_json(EXPORT / "bundle_manifest.json", {str(p.relative_to(EXPORT)): cr.sha256_file(p) for p in files})
ZIP = DRIVE / "exports" / f"{RUN_NAME}.zip"
with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(EXPORT.rglob("*")):
        if p.is_file():
            z.write(p, f"{RUN_NAME}/{p.relative_to(EXPORT)}")
print(f"bundle: {ZIP} ({ZIP.stat().st_size / 1e6:.1f} MB) sha256 {cr.sha256_file(ZIP)}")
'''), md("## 13. Summary"), code('''
t = TEST["at_thresholds"]["t_high"]
ci = TEST["bootstrap_95ci"]
print(f"run {RUN_NAME} | rfdetr-{MODEL_SIZE} | test images {TEST['images']} (held out)")
print(f"mAP50 {TEST['map50']:.3f} (95% CI {ci.get('map50')}) | pycocotools {COCO_X.get('map50', 0):.3f} | "
      f"mAP50-95 {COCO_X.get('map50_95', 0):.3f}")
print(f"at t_high={TEST['thresholds']['t_high']}: P {t['micro']['precision']:.3f} R {t['micro']['recall']:.3f} "
      f"F1 {t['micro']['f1']:.3f} | macro recall {t['macro_recall']:.3f} | FP/image {t['false_positives_per_image']:.2f}")
for name, v in t["per_class"].items():
    ap = TEST["ap50_per_class"][name]
    print(f"  {name:13s} AP50 {ap if ap is None else round(ap, 3)}  P {v['precision']:.3f}  R {v['recall']:.3f}  "
          f"F1 {v['f1']:.3f}  n={int(v['support'])}")
print("ONNX CPU latency (Colab):", {k: round(v) for k, v in TEST["latency_ms"]["total_ms"].items() if k != "n"})
print("cost:", COST)
checks = json.loads((M / "colab_ort_check.json").read_text())["result"]
print("ONNX Runtime", PINS["onnxruntime"], "check:", checks)
if SMOKE:
    assert checks == "PASS"
    print("\\nSMOKE TEST PASSED: set MODE = 'full' and Run all.")
else:
    print(f"\\nDone. Download {ZIP} and run on the Mac: .venv/bin/python training/import_bundle.py <zip>")
''')]
    return {"nbformat": 4, "nbformat_minor": 5, "cells": cells,
            "metadata": {"accelerator": "GPU", "colab": {"provenance": [], "gpuType": "T4"},
                         "kernelspec": {"display_name": "Python 3", "name": "python3"},
                         "language_info": {"name": "python"}}}


def render() -> str:
    return json.dumps(build(), indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT.relative_to(HERE.parent)} ({len(build()['cells'])} cells)")
    sys.exit(0)
