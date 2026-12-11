# Third-party notices

This file records third-party material used by VeriClaim and the terms under which it is used. The attribution
headers at the top of the source files listed below are the authoritative notices and must be kept.

## Adapted source code

The repositories below are public forks of the HackShield 2026 starter. Their authors granted permission to reuse
and adapt their code. None of them carries a licence file. Each adapted file keeps an attribution header naming the
source repository, commit and path.

| VeriClaim file | Adapted from (repository @ commit : path) | What was adapted |
|---|---|---|
| `backend/app/auth/security.py` | `ilyas-allali/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge` @ `cd92011a` : `backend/claimshield/portal/auth.py` | Password hashing, timing equalisation, lockout |
| `backend/app/extractors/text_safety.py` | `0xseljarida/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge` @ `6e98376` : `src/vericlaim/evidence/estimate_agent.py` | Squashed-text injection patterns |
| `backend/app/extractors/vision.py` | `0xseljarida/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge` @ `6e98376` : `src/vericlaim/evidence/image_agent.py` | SVG sanitiser allowlists and bounds |
| `training/vehide_prep.py` | `lamii21/…` @ `cd35682` : `src/vericlaim/vision/vehide.py`; `ilyas-allali/…` @ `cd92011a` : `backend/extractors/evaluation/vehide.py` | VehiDE VIA annotation parsing |
| `training/det_metrics.py` | `ilyas-allali/…` @ `cd92011a` : `backend/extractors/evaluation/metrics.py` | Greedy IoU matching and P/R/F1 |
| `training/rfdetr_onnx.py` | `lamii21/…` @ `cd35682` : `src/vericlaim/vision/onnx_yolo.py` | Idea of a torch-free ONNX detector (rewritten) |

The notebook `training/colab/vericlaim_rfdetr_vehide.ipynb` embeds the three `training/` modules with the same
headers. Three modules credit a design idea in their docstrings without copying code: `backend/app/extractors/ocr.py`,
`backend/app/reporting/evidence_graph.py` and `backend/app/reporting/audit_kit.py`.

## Damage-detection model (optional, not distributed)

| Item | Detail |
|---|---|
| Model | YOLO26s fine-tuned on VehiDE, from `MEDBOUAYOUNE/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge` @ `84ab55cc` (`models/vehide_yolo26s.pt`), exported to ONNX by Admins7 |
| Licence | AGPL-3.0 (trained with Ultralytics; the licence is recorded in the weights' metadata). The ONNX export is a derivative work |
| Distribution | Not committed and not served by default. Pinned by SHA-256 in `configs/raster-detector.yaml`. Used for research and demonstration only |
| Benchmark reference | YOLO11n from `lamii21/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge` @ `1a6827d2`, evaluated only |

Details and obligations: [docs/vision-raster-detector.md](docs/vision-raster-detector.md).

## Datasets

| Dataset | Use | Terms |
|---|---|---|
| Official HackShield synthetic claims, policies and sample claim (`data/`, `contracts/`) | Development and acceptance tests | Provided by the organiser; unmodified (hashes in `contracts/official-fixtures.sha256`) |
| VehiDE (Kaggle `hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection`) | Evaluation of the optional detector | Listed on Kaggle as Apache-2.0; the archive has no licence file and contains third-party photographs. Images are never committed or redistributed |

## Open-source packages

Python dependencies are pinned in `pyproject.toml`; frontend dependencies in `frontend/package-lock.json`. Main
licences: Pydantic, FastAPI, SQLAlchemy, Alembic, jsonschema, PyYAML, pytest, ONNX Runtime (MIT); pypdf, uvicorn,
NumPy (BSD); rank-bm25, RapidOCR (Apache-2.0); Pillow (HPND); psycopg (LGPL-3.0, dynamically linked); defusedxml
(PSF); React, Vite, Tailwind CSS (MIT).

## Fonts

Source Sans 3 (`frontend/public/fonts/source-sans-3.woff2`), © Adobe, SIL Open Font License 1.1
(`frontend/public/fonts/OFL.txt`).
