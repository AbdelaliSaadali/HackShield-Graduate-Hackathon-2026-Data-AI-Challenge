# VIA parsing (compact `all_x`/`all_y` regions and standard `shape_attributes`, VIA 1.x region dicts,
#   `_via_img_metadata` wrapper) and the policy "official val file = held-out test" adapted from
#   lamii21/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge @ cd35682 : src/vericlaim/vision/vehide.py
#   and ilyas-allali/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge @ cd92011a :
#   backend/extractors/evaluation/vehide.py, used with the authors' permission.
# Upgrades: unknown class names are refused and counted, never guessed; file names from the JSON are
#   never used as paths; train/valid images that are byte-identical OR perceptually near-identical
#   (64-bit dHash) to a test image are removed; output files get opaque content-derived names; all
#   decoding runs in parallel worker processes; the split manifest is hashed so a resumed Colab run
#   can prove it trains on exactly the same split; a separate validate() re-checks the written dataset.
"""Turn the VehiDE Kaggle download into an RF-DETR COCO dataset with a sealed train/valid/test split.

Split policy (architecture §6.5): the official *val* annotation file is the held-out **test** split. It is
never used for training, threshold choice or model selection. A seeded fraction of the official *train*
file becomes **valid** (used for checkpoint selection and thresholds).

Output layout (RF-DETR COCO format):
    out/train/_annotations.coco.json + <sha16>.jpg ...
    out/valid/...
    out/test/...
    out/dataset_report.json, out/split_manifest.tsv

Run: python vehide_prep.py --root <kaggle download> --out <dir> [--limit N] [--workers N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

PREP_VERSION = "1.0.0"
Image.MAX_IMAGE_PIXELS = 60_000_000  # decompression-bomb guard (VehiDE photos are <= ~20 MP)

# VehiDE label -> our category. Order is fixed: COCO category ids are 1..7 in this order.
CLASSES: tuple[tuple[str, str], ...] = (
    ("be_den", "broken_lamp"),
    ("mat_bo_phan", "missing_part"),
    ("mop_lom", "dent"),
    ("rach", "tear"),
    ("thung", "puncture"),
    ("tray_son", "scratch"),
    ("vo_kinh", "broken_glass"),
)
VEHIDE_TO_NAME = dict(CLASSES)
CATEGORY_ID = {name: i + 1 for i, (_, name) in enumerate(CLASSES)}
LABEL_KEYS = ("class", "label", "name", "type", "damage")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
EXIF_ORIENTATION = 0x0112
MIN_BOX_PX = 2.0


@dataclass(frozen=True)
class Box:
    label: str  # our category name
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class Record:
    filename: str
    boxes: list[Box] = field(default_factory=list)


# ----------------------------------------------------------------------------- parsing
def _bounds(shape: dict[str, Any]) -> tuple[float, float, float, float] | None:
    name = shape.get("name")
    try:
        if name == "rect":
            x, y, w, h = (float(shape[k]) for k in ("x", "y", "width", "height"))
            return x, y, x + w, y + h
        if name == "circle":
            cx, cy, r = (float(shape[k]) for k in ("cx", "cy", "r"))
            return cx - r, cy - r, cx + r, cy + r
        if name == "ellipse":
            cx, cy, rx, ry = (float(shape[k]) for k in ("cx", "cy", "rx", "ry"))
            return cx - rx, cy - ry, cx + rx, cy + ry
        xs = [float(v) for v in shape.get("all_points_x") or []]
        ys = [float(v) for v in shape.get("all_points_y") or []]
    except (KeyError, TypeError, ValueError):
        return None
    if not xs or len(xs) != len(ys):
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _label(attrs: dict[str, Any]) -> str | None:
    for key in LABEL_KEYS:
        v = attrs.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def safe_filename(name: Any) -> str | None:
    """A bare file name from the JSON, or None. Names are only ever looked up in our own index."""
    if not isinstance(name, str) or not name or len(name) > 255:
        return None
    if "/" in name or "\\" in name or name in (".", "..") or "\x00" in name:
        return None
    return name if Path(name).suffix.lower() in IMAGE_EXTENSIONS else None


def parse_via(data: Any) -> tuple[list[Record], Counter]:
    """Parse a VIA document. Returns the records and a counter of everything skipped (with reasons)."""
    skipped: Counter = Counter()
    if isinstance(data, dict) and "_via_img_metadata" in data:
        data = data["_via_img_metadata"]
    entries = data.values() if isinstance(data, dict) else data if isinstance(data, list) else []
    records: list[Record] = []
    for entry in entries:
        if not isinstance(entry, dict):
            skipped["malformed_entry"] += 1
            continue
        filename = safe_filename(entry.get("filename") or entry.get("name"))
        if filename is None:
            skipped["unsafe_or_missing_filename"] += 1
            continue
        regions = entry.get("regions") or []
        if isinstance(regions, dict):
            regions = list(regions.values())
        rec = Record(filename)
        for region in regions:
            if not isinstance(region, dict):
                skipped["malformed_region"] += 1
                continue
            if "shape_attributes" in region:
                bounds = _bounds(region.get("shape_attributes") or {})
                raw = _label(region.get("region_attributes") or {})
            else:
                bounds = _bounds({"all_points_x": region.get("all_x"), "all_points_y": region.get("all_y")})
                raw = _label({k: v for k, v in region.items() if k not in ("all_x", "all_y")})
            if bounds is None:
                skipped["unsupported_shape"] += 1
                continue
            if raw not in VEHIDE_TO_NAME:
                skipped[f"unknown_class:{str(raw)[:40]}"] += 1
                continue
            rec.boxes.append(Box(VEHIDE_TO_NAME[raw], *bounds))
        records.append(rec)
    return records, skipped


def find_annotation_files(root: Path) -> dict[str, Path]:
    """Official files: *Train*via*.json -> 'train', *Val*via*.json -> 'test' (held out). Exactly one each."""
    found: dict[str, list[Path]] = {"train": [], "test": []}
    for p in sorted(root.rglob("*.json")):
        n = p.name.lower()
        if "via" not in n:
            continue
        if "train" in n:
            found["train"].append(p)
        elif "val" in n:
            found["test"].append(p)
    for split, paths in found.items():
        if len(paths) != 1:
            raise FileNotFoundError(f"expected exactly one {split} VIA file under {root}, found {len(paths)}")
    return {k: v[0] for k, v in found.items()}


def index_images(root: Path) -> tuple[dict[str, Path], list[str]]:
    """file name -> path for every image under root; names seen twice are reported and excluded."""
    seen: dict[str, Path] = {}
    dup: set[str] = set()
    for p in sorted(root.rglob("*")):
        if p.suffix.lower() in IMAGE_EXTENSIONS and p.is_file() and not p.is_symlink():
            if p.name in seen:
                dup.add(p.name)
            else:
                seen[p.name] = p
    for n in dup:
        seen.pop(n, None)
    return seen, sorted(dup)


# ----------------------------------------------------------------------------- per-image work
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dhash(img: Image.Image) -> int:
    g = img.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
    px = list(g.getdata())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def process_image(job: tuple[str, str, int]) -> dict[str, Any]:
    """Hash, fully decode, downscale and re-encode one image into the staging dir (worker process)."""
    src, staging, max_side = job
    path = Path(src)
    out: dict[str, Any] = {"src": src}
    try:
        out["sha256"] = sha256_file(path)
        with Image.open(path) as img:
            out["orientation"] = int(img.getexif().get(EXIF_ORIENTATION, 1) or 1)
            img.load()  # full decode: a truncated file raises here (LOAD_TRUNCATED_IMAGES stays off)
            out["width"], out["height"] = img.size
            rgb = img.convert("RGB")
        out["dhash"] = dhash(rgb)
        scale = min(1.0, max_side / max(rgb.size))
        if scale < 1.0:
            rgb = rgb.resize((max(1, round(rgb.width * scale)), max(1, round(rgb.height * scale))),
                             Image.Resampling.LANCZOS)
        name = out["sha256"][:16] + ".jpg"
        rgb.save(Path(staging) / name, format="JPEG", quality=92)  # no exif= argument: metadata dropped
        out.update(staged=name, out_width=rgb.width, out_height=rgb.height, scale=scale)
    except Exception as exc:  # noqa: BLE001 - every decode problem becomes a reported, skipped image
        out["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
    return out


# ----------------------------------------------------------------------------- preparation
def _popcount(x: int) -> int:
    return bin(x).count("1")


def _near(h: int, pool: list[int], max_distance: int) -> bool:
    return any(_popcount(h ^ p) <= max_distance for p in pool)


def split_train_valid(names: list[str], val_fraction: float, seed: int) -> tuple[set[str], set[str]]:
    ordered = sorted(names)
    random.Random(seed).shuffle(ordered)
    n_val = round(len(ordered) * val_fraction)
    return set(ordered[n_val:]), set(ordered[:n_val])


def prepare(root: Path, out: Path, *, val_fraction: float = 0.1, seed: int = 42, max_side: int = 1024,
            near_dup_distance: int = 2, limit: int | None = None, workers: int | None = None) -> dict[str, Any]:
    root, out = Path(root), Path(out)
    if out.exists():
        shutil.rmtree(out)
    staging = out / ".staging"
    staging.mkdir(parents=True)
    ann = find_annotation_files(root)
    index, dup_names = index_images(root)
    parsed: dict[str, list[Record]] = {}
    skipped: dict[str, dict[str, int]] = {}
    for split, path in ann.items():
        recs, sk = parse_via(json.loads(path.read_text(encoding="utf-8")))
        recs = sorted(recs, key=lambda r: r.filename)
        parsed[split] = recs[:limit] if limit else recs
        skipped[split] = dict(sk)

    report: dict[str, Any] = {
        "prep_version": PREP_VERSION,
        "params": {"val_fraction": val_fraction, "seed": seed, "max_side": max_side,
                   "near_dup_distance": near_dup_distance, "limit": limit},
        "annotation_files": {k: {"name": v.name, "sha256": sha256_file(v)} for k, v in ann.items()},
        "classes": [{"id": CATEGORY_ID[n], "name": n, "vehide": v} for v, n in CLASSES],
        "regions_skipped": skipped,
        "duplicate_file_names_excluded": dup_names,
        "missing_images": {}, "unreadable_images": [], "removed": Counter(),
    }

    jobs, owners = [], {}
    for split, recs in parsed.items():
        missing = [r.filename for r in recs if r.filename not in index]
        report["missing_images"][split] = len(missing)
        for r in recs:
            if r.filename in index and str(index[r.filename]) not in owners:
                owners[str(index[r.filename])] = r.filename
                jobs.append((str(index[r.filename]), str(staging), max_side))
    with ProcessPoolExecutor(max_workers=workers or os.cpu_count() or 2) as pool:
        results = {r["src"]: r for r in pool.map(process_image, jobs, chunksize=16)}
    info = {owners[src]: r for src, r in results.items()}
    for name, r in sorted(info.items()):
        if "error" in r:
            report["unreadable_images"].append({"file": name, "reason": r["error"]})

    def usable(rec: Record) -> dict[str, Any] | None:
        r = info.get(rec.filename)
        return r if r is not None and "error" not in r else None

    # Test first: it is the reference every other split is checked against for leakage.
    test, test_sha, test_hash = [], set(), []
    for rec in parsed["test"]:
        r = usable(rec)
        if r is None:
            continue
        if r["sha256"] in test_sha:
            report["removed"]["test_internal_duplicate"] += 1
            continue
        test_sha.add(r["sha256"])
        test_hash.append(r["dhash"])
        test.append(rec)
    trainval, seen_sha = [], set()
    for rec in parsed["train"]:
        r = usable(rec)
        if r is None:
            continue
        if r["sha256"] in test_sha:
            report["removed"]["train_identical_to_test"] += 1
        elif _near(r["dhash"], test_hash, near_dup_distance):
            report["removed"]["train_near_duplicate_of_test"] += 1
        elif r["sha256"] in seen_sha:
            report["removed"]["train_internal_duplicate"] += 1
        else:
            seen_sha.add(r["sha256"])
            trainval.append(rec)
    train_names, valid_names = split_train_valid([r.filename for r in trainval], val_fraction, seed)
    splits = {"train": [r for r in trainval if r.filename in train_names],
              "valid": [r for r in trainval if r.filename in valid_names], "test": test}

    manifest_lines, report["splits"] = [], {}
    for split, recs in splits.items():
        d = out / split
        d.mkdir()
        images, annotations, st = [], [], Counter()
        per_class: Counter = Counter()
        for rec in recs:
            r = info[rec.filename]
            s = r["scale"]
            boxes = []
            for b in rec.boxes:
                x0, y0 = max(0.0, b.x0 * s), max(0.0, b.y0 * s)
                x1, y1 = min(r["out_width"], b.x1 * s), min(r["out_height"], b.y1 * s)
                if (x0, y0, x1, y1) != (b.x0 * s, b.y0 * s, b.x1 * s, b.y1 * s):
                    st["boxes_clipped"] += 1
                if x1 - x0 < MIN_BOX_PX or y1 - y0 < MIN_BOX_PX:
                    st["boxes_degenerate_dropped"] += 1
                    continue
                boxes.append((b.label, x0, y0, x1, y1))
            if not boxes:
                st["images_without_valid_boxes_dropped"] += 1
                continue
            if r["orientation"] != 1:
                st["images_with_exif_orientation"] += 1  # boxes are in the stored frame; EXIF is stripped
            image_id = len(images) + 1
            os.replace(staging / r["staged"], d / r["staged"])  # dedup above => each staged file used once
            images.append({"id": image_id, "file_name": r["staged"], "width": r["out_width"],
                           "height": r["out_height"], "source_sha256": r["sha256"]})
            for label, x0, y0, x1, y1 in boxes:
                annotations.append({"id": len(annotations) + 1, "image_id": image_id,
                                    "category_id": CATEGORY_ID[label],
                                    "bbox": [round(x0, 2), round(y0, 2), round(x1 - x0, 2), round(y1 - y0, 2)],
                                    "area": round((x1 - x0) * (y1 - y0), 2), "iscrowd": 0})
                per_class[label] += 1
            manifest_lines.append(f"{split}\t{r['sha256']}\t{r['staged']}\t{len(boxes)}")
        coco = {"info": {"description": "VehiDE (Kaggle, Apache-2.0) prepared by VeriClaim", "version": PREP_VERSION},
                "licenses": [{"id": 1, "name": "Apache-2.0"}],
                "categories": [{"id": CATEGORY_ID[n], "name": n, "supercategory": "damage", "vehide_name": v}
                               for v, n in CLASSES],
                "images": images, "annotations": annotations}
        (d / "_annotations.coco.json").write_text(json.dumps(coco), encoding="utf-8")
        report["splits"][split] = {"images": len(images), "boxes": len(annotations),
                                   "boxes_per_class": {n: per_class.get(n, 0) for _, n in CLASSES}, **dict(st)}
    shutil.rmtree(staging)
    manifest = "\n".join(sorted(manifest_lines)) + "\n"
    (out / "split_manifest.tsv").write_text(manifest, encoding="utf-8")
    report["split_manifest_sha256"] = hashlib.sha256(manifest.encode()).hexdigest()
    report["removed"] = dict(report["removed"])
    report["preprocessing"] = (f"full decode (truncated files rejected), RGB, downscaled to <= {max_side} px "
                               "(LANCZOS), JPEG q92, EXIF and other metadata removed; boxes scaled and clipped")
    (out / "dataset_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


# ----------------------------------------------------------------------------- validation
def validate(out: Path, check_images: bool = True) -> list[str]:
    """Independent re-check of a written dataset. Returns a list of problems (empty = valid)."""
    out = Path(out)
    problems: list[str] = []
    seen: dict[str, str] = {}
    valid_ids = set(CATEGORY_ID.values())
    for split in ("train", "valid", "test"):
        f = out / split / "_annotations.coco.json"
        if not f.is_file():
            problems.append(f"{split}: missing annotation file")
            continue
        coco = json.loads(f.read_text(encoding="utf-8"))
        if [c["id"] for c in coco["categories"]] != sorted(valid_ids):
            problems.append(f"{split}: unexpected categories")
        imgs = {i["id"]: i for i in coco["images"]}
        if not imgs:
            problems.append(f"{split}: no images")
        for i in imgs.values():
            other = seen.setdefault(i["source_sha256"], split)
            if other != split:
                problems.append(f"leak: an image is in both {other} and {split}")
            p = out / split / i["file_name"]
            if not p.is_file():
                problems.append(f"{split}: missing file {i['file_name']}")
            elif check_images:
                try:
                    with Image.open(p) as im:
                        im.load()
                        if im.size != (i["width"], i["height"]):
                            problems.append(f"{split}: size mismatch {i['file_name']}")
                        if im.getexif():
                            problems.append(f"{split}: EXIF left in {i['file_name']}")
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"{split}: unreadable {i['file_name']} ({type(exc).__name__})")
        counted: Counter = Counter()
        for a in coco["annotations"]:
            img = imgs.get(a["image_id"])
            x, y, w, h = a["bbox"]
            if img is None:
                problems.append(f"{split}: annotation {a['id']} points to no image")
            elif a["category_id"] not in valid_ids:
                problems.append(f"{split}: annotation {a['id']} has unknown category")
            elif w < MIN_BOX_PX or h < MIN_BOX_PX or x < 0 or y < 0 or x + w > img["width"] + 0.01 \
                    or y + h > img["height"] + 0.01:
                problems.append(f"{split}: annotation {a['id']} out of bounds or degenerate")
            counted[a["category_id"]] += 1
        missing = valid_ids - set(counted)
        if missing and imgs:
            problems.append(f"{split}: no boxes for category ids {sorted(missing)}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--val-fraction", type=float, default=0.1)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--max-side", type=int, default=1024)
    ap.add_argument("--near-dup-distance", type=int, default=2)
    ap.add_argument("--limit", type=int, default=None, help="smoke test: first N records per official file")
    ap.add_argument("--workers", type=int, default=None)
    a = ap.parse_args(argv)
    rep = prepare(a.root, a.out, val_fraction=a.val_fraction, seed=a.seed, max_side=a.max_side,
                  near_dup_distance=a.near_dup_distance, limit=a.limit, workers=a.workers)
    problems = validate(a.out)
    print(json.dumps({"splits": rep["splits"], "removed": rep["removed"],
                      "unreadable": len(rep["unreadable_images"]), "manifest": rep["split_manifest_sha256"],
                      "problems": problems[:20]}, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
