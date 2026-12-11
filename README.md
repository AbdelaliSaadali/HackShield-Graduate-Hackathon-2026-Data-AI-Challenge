# VeriClaim

**Evidence-grounded motor-claim assessment with human review.**
Admins7 (Abdelali Saadali, Irfan Wahyudi): AXA HackShield Graduate Hackathon 2026, Data & AI track.

VeriClaim reads a motor claim (form, repair estimate, damage image), extracts evidence, checks it against a pinned
insurance policy and returns one of four outcomes. Every assertion in a decision cites its evidence and its policy
clause, and a separate validator re-checks it before publication. Anything uncertain goes to a person.

> Research prototype on synthetic data. It is not suitable for production use; see [Known limitations](#known-limitations).

## Contents

[Problem](#problem) · [Approach](#approach) · [Outcomes](#the-four-claim-outcomes) · [Architecture](#architecture) ·
[Screenshots](#screenshots) · [OCR and image analysis](#ocr-and-image-analysis) · [Security](#security-and-governance) ·
[Results](#verified-results) · [Installation](#installation) · [Demo](#demonstration) · [Structure](#repository-structure) ·
[Documentation](#documentation) · [Limitations](#known-limitations)

## Problem

Claims handlers compare a declaration, documents and photos against policy terms. Automating that with a language
model raises three risks: decisions that cannot be traced to evidence, instructions hidden in uploaded documents,
and fraud flags that act as accusations. The hackathon brief asks for a decision that is explainable, auditable and
safe when evidence is missing or contradictory.

## Approach

| Principle | Implementation |
|---|---|
| Evidence first | Extractors only *propose* facts. One Evidence Gateway promotes them, with a locator and a SHA-256 of the source file |
| Blind decision | The arbiter runs in a separate process and receives only a frozen snapshot of the evidence. It cannot read files, the database or the network |
| Independent check | A validator, written separately and never importing the arbiter, re-checks integrity, citations, arithmetic and route safety |
| Deterministic rules | Policy clauses, consistency rules and fraud indicators are versioned YAML and code. No model makes the coverage decision |
| Safe failure | Missing evidence, technical failures, OCR results and uncertain image detections go to human review. A fraud score is a risk indicator, never proof |
| Traceability | Append-only decisions and reviewer actions; a hash-chained audit log; an evidence graph per claim |

**Capabilities:** claim intake API and web workbench; form, text, PDF and SVG extraction in isolated processes;
policy binding and clause citations; consistency and fraud-risk rules; covered amount calculation; review queues
for reviewers and investigators; audit log with verification; evidence graph export (JSON, DOT, Markdown).
Optional: OCR for scanned PDFs and a damage detector for photos.

## The four claim outcomes

Results for the four official synthetic claims, [verified on the submitted commit](docs/test-results.md#2-official-synthetic-claims):

| Claim | Outcome | Route | Reason |
|---|---|---|---|
| CLM-SYN-001 | **covered**, €1,550 | automatic | Collision covered (C-01); repair €1,850 − deductible €300 (C-05) |
| CLM-SYN-002 | **undetermined** | human review | Repair evidence missing (C-03) |
| CLM-SYN-003 | **undetermined** | fraud review | Material contradictions on date and amount (C-04) |
| CLM-SYN-004 | **not covered** | automatic | Mechanical failure excluded (C-02) |

## Architecture

![Functional architecture](docs/architecture/diagrams/functional-architecture.png)

*Functional architecture: inputs, controlled intake, evidence and policy, decision and validation, outputs.*

![Secure architecture V6](docs/architecture/diagrams/secure-architecture-v6.png)

*Secure architecture V6: five trust zones. Extractor isolation is application-level, and recovery is documented
but not tested.*

![Claim-processing workflow](docs/architecture/diagrams/claim-processing-workflow.png)

*Claim-processing workflow as implemented.*

Component responsibilities, security boundaries and failure behaviour:
[docs/architecture/README.md](docs/architecture/README.md).

### Technology

| Layer | Stack |
|---|---|
| Backend | Python 3.12+, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, uvicorn |
| Storage | PostgreSQL 16 (Docker); local content-addressed file store for artifacts |
| Extraction | pypdf, defusedxml, rank-bm25; optional RapidOCR 3.x and ONNX Runtime |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS; Playwright browser tests |
| Training kit | Google Colab notebook (RF-DETR), not required at runtime |

### Backend modules (`backend/app/`)

| Module | Role |
|---|---|
| `api/`, `auth/` | HTTP routes, bearer-token authentication, five roles |
| `intake/`, `services/intake.py` | Submission validation and idempotent intake |
| `extractors/`, `sandbox.py` | Isolated extractors (form, text, PDF, SVG, OCR, raster) |
| `evidence/` | Evidence Gateway, provenance, frozen snapshot |
| `policy/`, `risk/` | Policy registry, clause selection, consistency and fraud rules |
| `decision/` | Blind arbiter and independent validator |
| `orchestration/`, `worker.py`, `services/jobs.py` | Fixed pipeline and durable job worker |
| `services/review.py` | Review queues and reviewer actions |
| `storage/`, `reporting/` | Persistence, audit chain, evidence graph, audit kit |

## Screenshots

![Claims overview](docs/assets/screenshots/claims-overview.png)

*Claims overview: decision, route and status for each claim.*

![CLM-SYN-001 covered](docs/assets/screenshots/claim-001-covered.png)

*CLM-SYN-001: covered automatically. Each step of the amount calculation cites its evidence and clause.*

![Evidence graph](docs/assets/screenshots/evidence-graph.png)

*Decision trace: each assertion links to its evidence and the source file's SHA-256.*

All screens (four outcomes, review, audit, OCR, image detection): [docs/walkthrough.md](docs/walkthrough.md).

## OCR and image analysis

Both are off by default and can only lower automation: their results route a claim to human review.

| | OCR (RapidOCR) | Damage detector (YOLO26s, ONNX) |
|---|---|---|
| Input | PDF pages without a text layer | PNG/JPEG photos |
| Enable | `make setup-ocr`, `VERICLAIM_OCR_ENGINE=rapidocr` | `VERICLAIM_RASTER_DETECTOR=relu_yolo26s_o2m` + pinned model file |
| Measured | Amounts read correctly in 20/20 synthetic estimates at each of three scan qualities | mAP50 0.496 on 2,322 held-out VehiDE images |
| Main limits | Untested on photos, handwriting, tables; `dd-mm-yyyy` dates not parsed | Weak on dents, tears, scratches (AP50 ≈ 0.30); false alarms on undamaged cars not measured; AGPL-3.0, research use only |
| Docs | [ocr.md](docs/ocr.md) | [vision-raster-detector.md](docs/vision-raster-detector.md) |

![RapidOCR line boxes and confidence](docs/assets/ocr/ocr-2-recognition.png)

*OCR on a synthetic scanned estimate: each recognised line, its confidence against the 0.80 floor, and the field it
feeds. Illustrated pipeline and evaluation: [docs/ocr.md](docs/ocr.md).*

The default image path analyses SVG damage drawings from their geometry. An RF-DETR
[training kit](docs/training/colab-rfdetr.md) is included; its training was not completed.

## Security and governance

- **Intake:** type from magic bytes; SVG scripts and PDF JavaScript rejected; limits of 12 files, 15 MiB per file,
  50 MiB per claim; idempotency keys; rate limits; account lockout.
- **Isolation:** extractors and the arbiter run in child processes with a scrubbed environment, resource limits
  and an audit hook that denies file, network and process access.
- **Prompt injection:** document text is filtered; instructions in a document cannot change a rule or a route.
- **Access:** five roles; a user without access to a claim receives 404; nobody reviews their own claim; overrides
  need a written reason and valid citations.
- **Audit:** decisions, reviewer actions and audit events are append-only (database triggers); the audit log is a
  hash chain checked by `GET /audit/verify`. Audit payloads hold IDs and codes, not claim content.
- **Data:** synthetic data only; no secrets or dataset images in Git; the official fixtures are hash-checked before
  every test run.

## Verified results

Run on the submitted commit `dba6a71` (details: [docs/test-results.md](docs/test-results.md)):

| Measure | Result |
|---|---|
| Backend test suite (`make test`, incl. PostgreSQL integration) | 561 passed, 0 failed |
| Line coverage of `backend/app` | 89 % |
| Official claims matching the expected outcome | 4 / 4 |
| Mean processing time per official claim | 626 ms (n = 4, one machine) |
| External API calls | 0 |

These are tests on synthetic data. They do not measure real-world accuracy.

## Installation

Requirements: Python 3.12 or 3.13, Node.js 22.18+, Docker with Compose, `make`.

```bash
make setup            # Python venv (.venv): core, API, database, ONNX Runtime; no PyTorch
make frontend-setup   # frontend dependencies (npm ci)
make up               # creates .env with random secrets (once), starts PostgreSQL, applies migrations
make test             # fixture hashes + full backend suite with coverage
```

`make test-offline` runs the suite without Docker (database tests skipped). `make lint` runs ruff.

## Demonstration

```bash
make dev              # PostgreSQL, API, worker and UI; open http://127.0.0.1:5173
# second terminal
make seed-synthetic   # one demo user per role; passwords are printed once
make demo-claims      # submits the four official claims over HTTP (demo-submitter password)
```

Log in as `demo-admin` or `demo-auditor` to see all claims, `demo-reviewer` for CLM-SYN-002,
`demo-investigator` for CLM-SYN-003, `demo-submitter` for the claimant view. Step-by-step script:
[docs/demo-runbook.md](docs/demo-runbook.md).

Without the UI, `make demo` runs the four claims offline and writes
`results/cases/<id>/{decision,evidence-store,provenance,trace}.json`. Other targets: `make api`, `make worker`,
`make openapi`, `make down` (stops PostgreSQL and keeps its data).

## Repository structure

```
backend/app/          application code (modules above)
backend/migrations/   Alembic migrations
backend/tests/        unit, contracts, security, e2e, generalization, integration, training
frontend/             React workbench and its tests
configs/              policy rules, fraud rules, detector pin (YAML)
contracts/            official EvidenceStore schema and fixture hashes
data/                 official synthetic fixtures (unmodified)
training/             RF-DETR Colab training kit
scripts/              development, demo and evaluation helpers
docs/                 documentation (index: docs/README.md)
```

## Documentation

Full index: [docs/README.md](docs/README.md). Main entry points:

| Topic | Document |
|---|---|
| Architecture as implemented | [docs/architecture/README.md](docs/architecture/README.md) |
| Implementation status | [docs/progress.md](docs/progress.md) |
| API and database | [docs/api.md](docs/api.md), [docs/database-schema.md](docs/database-schema.md) |
| Test results | [docs/test-results.md](docs/test-results.md) |
| Final report | [docs/report/VeriClaim_Final_Report.pdf](docs/report/VeriClaim_Final_Report.pdf) |
| Third-party code, model and data | [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) |
| Hackathon brief and rules (organiser) | [BRIEF.md](BRIEF.md), [SUBMISSION.md](SUBMISSION.md), [EVALUATION.md](EVALUATION.md) |

## Known limitations

- Synthetic data only: four official claims plus adversarial tests; no held-out set of realistic claims.
- The fraud score is an uncalibrated heuristic, used to order review work.
- OCR and the damage detector are experimental and limited as described above.
- Isolation is application-level, not an OS sandbox. No SSO/MFA, object storage, malware scanning, encryption at
  rest or tested backups.

Full list: [docs/known-limitations.md](docs/known-limitations.md).
