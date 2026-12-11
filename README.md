# VeriClaim: evidence-grounded auto claims (HackShield 2026)

Source of truth: [`architecture.md`](architecture.md) (V6.1). Status: **M1/M2 decision and persistence pipeline, M3 evidence tools and optional extractors, and a local demonstration UI.** Local branch `BRANCH_Admins7`.

```
claim form + attachments
  → intake (size limits, magic-byte typing, SVG/PDF active-content rejection, opaque IDs)
  → isolated extractors (form, TXT/PDF, SVG damage drawings; child processes, capability-denied, deadline, generation tokens)
  → evidence gateway (only promotion authority, per-source field allowlist, provenance sidecar)
  → trusted policy registry (sha256-pinned) + clause applicability (rules) + BM25 (recorded)
  → consistency / fraud triage (deterministic rules, ADR-0002 materiality)
  → frozen canonical EvidenceStore snapshot (official schema, sha256)
  → blind arbiter (separate process, sees ONLY the snapshot bytes)
  → independent validator (L0–L3 + route safety, re-derived from the trusted registry)
  → published decision, or a safe review state
```

## Local demonstration UI

Prerequisites are Python 3.12 or 3.13, Node.js 22.18 or later, and Docker with Compose.
Install both dependency sets from the repository root, then start the workbench.

```bash
make setup
make frontend-setup
make dev
```

Open [the local workbench](http://127.0.0.1:5173). `make dev` starts PostgreSQL
and applies migrations before running the FastAPI server, durable worker, and
Vite. The frontend uses the same-origin `/api` development proxy. The API and
UI bind to loopback. Press Ctrl+C to stop the API, worker, and UI.
Use `make down` to stop PostgreSQL and retain its volume. Set
`VERICLAIM_API_PORT` and `VERICLAIM_UI_PORT` if either app port is in use.

### Load the official cases

Keep `make dev` running. In another terminal:

```bash
make seed-synthetic
make demo-claims
```

Save the generated passwords in the local terminal when accounts are created.
The seed leaves existing users and passwords intact. At the prompt, enter the
`demo-submitter` password. The helper sends the official JSON and actual fixture
attachments over HTTP using stable idempotency keys. It can replay its own
submissions. Previously submitted claims with the same IDs can be inspected
through their existing records. The demonstration does not seed decision data.

Use `demo-admin` or `demo-auditor` to inspect all four cases and audit events.
Use `demo-reviewer` for CLM-SYN-002 and `demo-investigator` for CLM-SYN-003.
Use `demo-submitter` to see the restricted claimant view.

- **001** shows a covered automatic assessment. Follow the eligible amount
  assertion to the repair estimate and deductible clause.
- **002** shows missing repair evidence and human review. Inspect C-03 and
  the visual reliability finding, then claim the task and record an
  information request.
- **003** shows the fraud-review route and the material date and amount
  contradictions in the investigator view.
- **004** shows the exclusion and the estimate discrepancies retained in the
  record as non-material.

See the [design and UI limits](docs/vericlaim-ui.md) for the evidence viewer,
role scope, and coverage. Experimental OCR and raster inference remain off by
default. Browser checks use a disposable database and can be run by following
the [browser test setup](docs/vericlaim-ui.md#browser-integration-tests).

## Commands
```bash
make setup         # Python 3.12+ venv (.venv, ~314 MB): core + API/DB + ONNX Runtime CPU inference; no torch
make up            # creates .env with random secrets (once), starts PostgreSQL in Docker, migrates
make test          # fixture hashes, then the full suite incl. PostgreSQL integration tests, with coverage
make test-offline  # M1 suite without Docker
make api           # API on http://127.0.0.1:8000 (interactive docs at /docs)
make worker        # durable job worker (processes submitted claims)
make seed-synthetic  # demo users, one per role (passwords printed once)
make demo          # runs the 4 official claims offline (M1 CLI) → results/
make lint
make notebook      # regenerate the Colab training notebook from training/*.py
make import-model BUNDLE=~/Downloads/<run>.zip   # validate a Colab-trained model on this Mac
.venv/bin/python -m app.cli reject-demo --claims data/synthetic-dataset/claims.json   # validator catching tampered proposals
```

## Experimental extractors (off by default)
```bash
make setup-ocr                                   # optional RapidOCR 3.x engine
VERICLAIM_OCR_ENGINE=rapidocr make dev           # OCR for image-only PDF pages; results always go to human review
VERICLAIM_RASTER_DETECTOR=relu_yolo26s_o2m make dev   # PNG/JPEG damage detector; needs the pinned ONNX file under var/ (not in Git)
```
Details and limits: `docs/ocr-fallback.md`, `docs/vision-raster-detector.md` (AGPL-3.0 model, research use only).

## Submission documents
- Final report: `docs/report/VeriClaim_Final_Report.pdf` (source `VeriClaim_Final_Report.md`; rebuild with
  `python3 docs/report/build_report.py`, needs the `markdown` package and Google Chrome).
- Verified test results: `docs/test-results.md`. Demo script for the four official claims: `docs/demo-runbook.md`.
- Screenshots and their provenance: `docs/report/assets/screenshots/SCREENSHOT_INDEX.md`.

## Layout
`backend/app/{domain,intake,extractors,evidence,policy,risk,decision,orchestration,observability,storage,services,auth,api}`, `backend/migrations/`,
`configs/*.yaml` (rules), `contracts/` (official schema and fixture hashes), `data/` (official fixtures, unmodified),
`training/` (Colab RF-DETR kit, `training/colab/*.ipynb`), `backend/tests/{unit,contracts,security,e2e,generalization,integration,training}`, `docs/{plan,adr,progress.md,reuse-register.md,known-limitations.md}`.

Outputs per case: `results/cases/<id>/{decision,evidence-store,provenance,trace}.json`, plus `results/example-decision.json` and `results/run-summary.json`.

API: `docs/api.md` (+ `docs/api/openapi.json`). Database: `docs/database-schema.md`. Design: `docs/adr/0003-persistence-api-auth.md`. Damage-model training (Colab): `docs/training/colab-rfdetr.md`, ADR-0004.

Owners A–E: see `docs/plan/00-initial-assessment.md`. Limitations: `docs/known-limitations.md`.
