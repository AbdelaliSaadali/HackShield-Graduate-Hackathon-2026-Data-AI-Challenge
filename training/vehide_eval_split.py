"""Build the held-out VehiDE TEST split (official `0Val_via_annos.json`) as COCO, for evaluation ONLY.

Unlike vehide_prep.py (which builds train/valid/test for training), this needs neither the train annotations nor
the train images, and it does not re-encode or resize anything: every usable official-val image is hard-linked
(same bytes) under an opaque content-derived name, so models see the original photo. Box rules are the same as
vehide_prep.py and as reLU / TwinNeurons documented: polygons -> boxes, clipped to the image, boxes under 2 px
dropped, unknown class names refused; images that do not fully decode are reported and excluded.

Nothing here selects, tunes or trains anything. Output stays outside Git (var/ is ignored).

    python -I training/vehide_eval_split.py --root <dir with 0Val_via_annos.json + images> --out <new dir>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vehide_prep as V  # noqa: E402


def build(root: Path, out: Path) -> dict:
    root, out = Path(root), Path(out)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty; refusing to overwrite")
    ann = [p for p in sorted(root.rglob("*.json")) if "via" in p.name.lower() and "val" in p.name.lower()
           and "train" not in p.name.lower()]
    if len(ann) != 1:
        raise FileNotFoundError(f"expected exactly one official val VIA file under {root}, found {len(ann)}")
    recs, skipped = V.parse_via(json.loads(ann[0].read_text(encoding="utf-8")))
    index, dup_names = V.index_images(root)
    out.mkdir(parents=True, exist_ok=True)
    images, annotations, st, per_class, unreadable, seen = [], [], Counter(), Counter(), [], set()
    for rec in sorted(recs, key=lambda r: r.filename):
        src = index.get(rec.filename)
        if src is None:
            st["missing_image"] += 1
            continue
        try:
            with Image.open(src) as im:
                orientation = int(im.getexif().get(V.EXIF_ORIENTATION, 1) or 1)
                im.load()  # full decode: truncated files are rejected, as in vehide_prep.py
                w, h = im.size
        except Exception as exc:  # noqa: BLE001 - reported, not used
            unreadable.append({"file": rec.filename, "reason": f"{type(exc).__name__}: {str(exc)[:100]}"})
            continue
        if orientation != 1:  # boxes are in the stored frame; the harness applies EXIF -> would mismatch
            st["excluded_exif_orientation"] += 1
            continue
        sha = V.sha256_file(src)
        if sha in seen:
            st["internal_duplicate"] += 1
            continue
        seen.add(sha)
        boxes = []
        for b in rec.boxes:
            x0, y0, x1, y1 = max(0.0, b.x0), max(0.0, b.y0), min(float(w), b.x1), min(float(h), b.y1)
            if (x0, y0, x1, y1) != (b.x0, b.y0, b.x1, b.y1):
                st["boxes_clipped"] += 1
            if x1 - x0 < V.MIN_BOX_PX or y1 - y0 < V.MIN_BOX_PX:
                st["boxes_degenerate_dropped"] += 1
                continue
            boxes.append((b.label, x0, y0, x1, y1))
        if not boxes:
            st["images_without_valid_boxes_dropped"] += 1
            continue
        name = sha[:16] + src.suffix.lower()
        os.link(src, out / name)
        image_id = len(images) + 1
        images.append({"id": image_id, "file_name": name, "width": w, "height": h, "source_sha256": sha,
                       "source_name": rec.filename})
        for label, x0, y0, x1, y1 in boxes:
            annotations.append({"id": len(annotations) + 1, "image_id": image_id, "category_id": V.CATEGORY_ID[label],
                                "bbox": [round(x0, 2), round(y0, 2), round(x1 - x0, 2), round(y1 - y0, 2)],
                                "area": round((x1 - x0) * (y1 - y0), 2), "iscrowd": 0})
            per_class[label] += 1
    coco = {"info": {"description": "VehiDE official val = held-out TEST (evaluation only), original images"},
            "categories": [{"id": V.CATEGORY_ID[n], "name": n, "supercategory": "damage", "vehide_name": v}
                           for v, n in V.CLASSES],
            "images": images, "annotations": annotations}
    (out / "_annotations.coco.json").write_text(json.dumps(coco), encoding="utf-8")
    report = {"annotation_file": {"name": ann[0].name, "sha256": V.sha256_file(ann[0])},
              "records": len(recs), "regions_skipped": dict(skipped), "duplicate_file_names_excluded": dup_names,
              "unreadable_images": unreadable, "images": len(images), "boxes": len(annotations),
              "boxes_per_class": {n: per_class.get(n, 0) for _, n in V.CLASSES}, **dict(st),
              "annotations_sha256": V.sha256_file(out / "_annotations.coco.json")}
    (out / "split_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    r = build(a.root, a.out)
    print(json.dumps({k: v for k, v in r.items() if k != "unreadable_images"}, indent=1))
    print("unreadable:", r["unreadable_images"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
