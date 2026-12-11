"""Import a model bundle exported by the Colab notebook and validate it on this Mac.

    .venv/bin/python training/import_bundle.py ~/Downloads/rfdetr-small-v1.zip [--threads 4]

1. Extracts the zip safely (no absolute paths, '..', links; size limits) into var/models/.staging/.
2. Verifies every file against bundle_manifest.json (sha256) and the ONNX hash in model_card.json.
3. Moves it to var/models/<run_id>/ (gitignored) and runs the ONNX Runtime check (pinned versions,
   parity with the Colab reference, latency, memory) with this Mac's onnxruntime.
4. Writes results/eval/<run_id>/mac_ort_check.json and prints a summary. Exit code 0 only on PASS.
Nothing is downloaded and no credential is involved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from colab_runtime import safe_extract_zip, write_json

REPO = Path(__file__).resolve().parent.parent
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
REQUIRED = ("model.onnx", "model_card.json", "bundle_manifest.json", "parity/reference.json")


class BundleError(Exception):
    pass


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(bundle: Path) -> dict[str, Any]:
    """Every file listed with the right hash, nothing unlisted, ONNX hash consistent with the card."""
    for r in REQUIRED:
        if not (bundle / r).is_file():
            raise BundleError(f"missing {r}")
    manifest = json.loads((bundle / "bundle_manifest.json").read_text(encoding="utf-8"))
    present = {str(p.relative_to(bundle)) for p in bundle.rglob("*") if p.is_file()} - {"bundle_manifest.json"}
    if extra := present - set(manifest):
        raise BundleError(f"files not in bundle_manifest.json: {sorted(extra)[:5]}")
    if missing := set(manifest) - present:
        raise BundleError(f"files listed but missing: {sorted(missing)[:5]}")
    if bad := [f for f, h in manifest.items() if _sha(bundle / f) != h]:
        raise BundleError(f"sha256 mismatch: {sorted(bad)[:5]}")
    card = json.loads((bundle / "model_card.json").read_text(encoding="utf-8"))
    if card.get("onnx_sha256") != manifest["model.onnx"]:
        raise BundleError("model_card.json onnx_sha256 does not match model.onnx")
    if not RUN_ID.match(str(card.get("run_id", ""))):
        raise BundleError("model_card.json has no valid run_id")
    return card


def import_bundle(archive: Path, *, models_dir: Path, results_dir: Path, threads: int | None = None,
                  runs: int = 40, force: bool = False) -> dict[str, Any]:
    import validate_onnx  # needs the [vision] extra; imported late so verification errors come first

    staging = models_dir / ".staging"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        safe_extract_zip(archive, staging, max_bytes=2 * 10**9, max_files=5_000)
        tops = [p for p in staging.iterdir()]
        if len(tops) != 1 or not tops[0].is_dir():
            raise BundleError("the zip must contain exactly one top-level run directory")
        card = verify(tops[0])
        target = models_dir / card["run_id"]
        if target.exists():
            if not force:
                raise BundleError(f"{target} already exists (use --force to replace it)")
            shutil.rmtree(target)
        shutil.move(str(tops[0]), target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    report = validate_onnx.check(target, threads=threads, runs=runs)
    report["archive_sha256"] = _sha(archive)
    out = results_dir / card["run_id"] / "mac_ort_check.json"
    write_json(out, report)
    return {"run_id": card["run_id"], "bundle": str(target), "report": str(out), "result": report["result"],
            "card": card, "check": report}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Import + validate a Colab RF-DETR bundle on this Mac")
    ap.add_argument("archive", type=Path)
    ap.add_argument("--models-dir", type=Path, default=REPO / "var" / "models")
    ap.add_argument("--results-dir", type=Path, default=REPO / "results" / "eval")
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--runs", type=int, default=40)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    try:
        r = import_bundle(a.archive, models_dir=a.models_dir, results_dir=a.results_dir, threads=a.threads,
                          runs=a.runs, force=a.force)
    except (BundleError, ValueError, OSError) as exc:
        print(f"IMPORT REFUSED: {exc}", file=sys.stderr)
        return 2
    m = r["card"].get("metrics_test", {})
    print(f"\nimported {r['run_id']} -> {r['bundle']}")
    if m:
        t = m.get("at_t_high", {})
        print(f"Colab held-out test: mAP50 {m.get('map50', float('nan')):.3f}  P {t.get('precision', 0):.3f}  "
              f"R {t.get('recall', 0):.3f}  F1 {t.get('f1', 0):.3f}")
    lat = r["check"].get("latency", {}).get("total_ms", {})
    print(f"Mac ONNX Runtime check: {r['result']}  (latency p50 {lat.get('p50_ms', 0):.0f} ms, "
          f"p95 {lat.get('p95_ms', 0):.0f} ms; report {r['report']})")
    return 0 if r["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
