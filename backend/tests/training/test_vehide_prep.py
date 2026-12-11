"""VehiDE preparation: parsing, leakage removal, box scaling/clipping, deterministic sealed split."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

import vehide_prep as vp  # noqa: E402


def photo(path: Path, seed: int, size=(1600, 1200), exif: bool = False) -> None:
    """A distinct, deterministic 'photo' (random blocks, so dHashes differ between seeds)."""
    rnd = random.Random(seed)
    img = Image.new("RGB", size)
    for _ in range(40):
        x0, y0 = rnd.randrange(size[0]), rnd.randrange(size[1])
        img.paste(tuple(rnd.randrange(256) for _ in range(3)),
                  (x0, y0, min(size[0], x0 + rnd.randrange(50, 600)), min(size[1], y0 + rnd.randrange(50, 600))))
    kw = {}
    if exif:
        e = Image.Exif()
        e[0x0112] = 1
        e[0x010F] = "PhoneMaker"
        kw["exif"] = e
    img.save(path, "JPEG", quality=90, **kw)


def region(cls: str, x0, y0, x1, y1, compact=True) -> dict:
    if compact:
        return {"all_x": [x0, x1, x1, x0], "all_y": [y0, y0, y1, y1], "class": cls}
    return {"shape_attributes": {"name": "rect", "x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0},
            "region_attributes": {"class": cls}}


@pytest.fixture
def vehide(tmp_path) -> Path:
    root = tmp_path / "vehide"
    imgs = root / "image" / "image"
    imgs.mkdir(parents=True)
    classes = [v for v, _ in vp.CLASSES]
    train, test = {}, {}
    for i in range(40):  # train: every class present
        name = f"tr{i:03d}.jpg"
        photo(imgs / name, i, exif=(i == 0))
        train[name] = {"name": name, "regions": [region(classes[i % 7], 100, 100, 700, 500, compact=i % 2 == 0),
                                                 region(classes[(i + 3) % 7], 900, 600, 1650, 1300)]}  # overflows
    for i in range(14):
        name = f"te{i:03d}.jpg"
        photo(imgs / name, 1000 + i)
        test[name] = {"name": name, "regions": [region(classes[i % 7], 200, 200, 800, 700)]}
    # leakage: a train file byte-identical to a test image, and one re-encoded (near-duplicate)
    (imgs / "leak_exact.jpg").write_bytes((imgs / "te000.jpg").read_bytes())
    Image.open(imgs / "te001.jpg").save(imgs / "leak_near.jpg", "JPEG", quality=60)
    for n in ("leak_exact.jpg", "leak_near.jpg"):
        train[n] = {"name": n, "regions": [region("tray_son", 10, 10, 300, 300)]}
    # truncated file, unknown class, traversal name, missing file
    good = (imgs / "tr001.jpg").read_bytes()
    (imgs / "broken.jpg").write_bytes(good[: len(good) // 3])
    train["broken.jpg"] = {"name": "broken.jpg", "regions": [region("rach", 10, 10, 300, 300)]}
    train["tr002.jpg"]["regions"].append(region("unicorn_damage", 1, 1, 50, 50))
    train["evil"] = {"name": "../../etc/passwd.jpg", "regions": []}
    train["ghost.jpg"] = {"name": "ghost.jpg", "regions": [region("rach", 1, 1, 50, 50)]}
    (root / "0Train_via_annos.json").write_text(json.dumps(train))
    (root / "0Val_via_annos.json").write_text(json.dumps(test))
    return root


def test_parse_both_region_formats_and_refuse_unknown():
    recs, skipped = vp.parse_via({"a.jpg": {"name": "a.jpg", "regions": [region("mop_lom", 1, 2, 30, 40),
                                                                        region("vo_kinh", 5, 5, 9, 9, False),
                                                                        region("???", 1, 1, 2, 2)]},
                                  "b": {"filename": "../x.jpg", "regions": []}})
    assert [(b.label, b.x0, b.y1) for b in recs[0].boxes] == [("dent", 1.0, 40.0), ("broken_glass", 5.0, 9.0)]
    assert skipped["unknown_class:???"] == 1 and skipped["unsafe_or_missing_filename"] == 1


def test_prepare_end_to_end(vehide, tmp_path):
    out = tmp_path / "coco"
    rep = vp.prepare(vehide, out, val_fraction=0.25, seed=7, workers=2)
    assert vp.validate(out) == []
    assert rep["removed"] == {"train_identical_to_test": 1, "train_near_duplicate_of_test": 1}
    assert [u["file"] for u in rep["unreadable_images"]] == ["broken.jpg"]
    assert rep["missing_images"]["train"] == 1
    assert rep["regions_skipped"]["train"] == {"unknown_class:unicorn_damage": 1, "unsafe_or_missing_filename": 1}
    s = rep["splits"]
    assert (s["train"]["images"], s["valid"]["images"], s["test"]["images"]) == (30, 10, 14)
    assert s["train"]["boxes_clipped"] + s["valid"]["boxes_clipped"] == 40  # every second box overflowed


def test_boxes_are_scaled_with_the_image(vehide, tmp_path):
    out = tmp_path / "coco"
    vp.prepare(vehide, out, max_side=800, workers=1)
    coco = json.loads((out / "test" / "_annotations.coco.json").read_text())
    img = coco["images"][0]
    assert (img["width"], img["height"]) == (800, 600)  # 1600x1200 * 0.5
    ann = next(a for a in coco["annotations"] if a["image_id"] == img["id"])
    assert ann["bbox"] == [100.0, 100.0, 300.0, 250.0]  # (200,200)-(800,700) * 0.5
    assert img["file_name"] == img["source_sha256"][:16] + ".jpg"  # opaque name, not the original


def test_exif_is_stripped(vehide, tmp_path):
    out = tmp_path / "coco"
    vp.prepare(vehide, out, workers=1)
    for split in ("train", "valid"):
        for p in (out / split).glob("*.jpg"):
            with Image.open(p) as im:
                assert not im.getexif()


def test_split_is_deterministic_and_sealed(vehide, tmp_path):
    a = vp.prepare(vehide, tmp_path / "a", seed=3, workers=2)["split_manifest_sha256"]
    b = vp.prepare(vehide, tmp_path / "b", seed=3, workers=1)["split_manifest_sha256"]
    c = vp.prepare(vehide, tmp_path / "c", seed=4, workers=1)["split_manifest_sha256"]
    assert a == b != c


def test_validate_catches_corruption(vehide, tmp_path):
    out = tmp_path / "coco"
    vp.prepare(vehide, out, workers=1)
    f = out / "valid" / "_annotations.coco.json"
    coco = json.loads(f.read_text())
    coco["annotations"][0]["bbox"] = [-5, 0, 10, 10]
    coco["images"].append(dict(coco["images"][0], id=999))  # same source image twice is fine within a split,
    test_img = json.loads((out / "test" / "_annotations.coco.json").read_text())["images"][0]
    coco["images"].append(dict(test_img, id=1000))  # ...but a test image inside valid is a leak
    f.write_text(json.dumps(coco))
    problems = vp.validate(out, check_images=False)
    assert any("out of bounds" in p for p in problems) and any(p.startswith("leak:") for p in problems)


def test_limit_for_smoke_runs(vehide, tmp_path):
    rep = vp.prepare(vehide, tmp_path / "s", limit=10, val_fraction=0.2, workers=1)
    assert rep["splits"]["test"]["images"] == 10 and rep["params"]["limit"] == 10
