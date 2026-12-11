# VeriClaim architecture (as implemented)

This page describes the architecture that is implemented and tested on branch `BRANCH_Admins7`. Two other documents
are related but have different roles:

| Document | Role |
|---|---|
| This page | The implemented system: components, boundaries, failure behaviour |
| [design-specification-v6.1.md](design-specification-v6.1.md) | The V6.1 design contract written before implementation (requirements, not facts) |
| [`ARCHITECTURE.md`](../../ARCHITECTURE.md) | The organiser's starter reference architecture (French, unchanged) |

Where the implementation differs from the specification, this page is authoritative. Section 7 lists the
specified items that are not implemented.

## 1. Functional architecture

![Functional architecture](diagrams/functional-architecture.png)

*Figure 1. Final functional architecture. Five stages, from inputs to outputs. Model-extracted text and image
findings stay untrusted until the Evidence Gateway accepts them; original files are kept in private artifact
storage, not in PostgreSQL.*

## 2. Secure architecture (V6)

![Secure architecture V6](diagrams/secure-architecture-v6.png)

*Figure 2. Final secure architecture V6. Five trust zones. Data moves from left to right, and each zone sees less
than the previous one. The diagram states two real limits: extractor isolation is application-level (audit hooks
and resource limits, not an OS sandbox), and recovery procedures are documented but not verified.*

## 3. Claim-processing workflow

![Claim-processing workflow](diagrams/claim-processing-workflow.png)

*Figure 3. Implemented claim-processing workflow in six steps. "Safe file checks" are type, size, structure and
active-content rules (SVG sanitisation, PDF JavaScript rejection); no antivirus engine is integrated.*

| Step | Implementation | Output | On failure |
|---|---|---|---|
| 1. Submit | `POST /claims` with form JSON and attachments | Accepted claim and queued job | 4xx with a named error; nothing stored |
| 2. Validate and store | `intake/validate.py`, `services/intake.py`, `storage/objects.py` | Claim, artifacts (SHA-256), job, audit events, in one transaction | `422 invalid_submission` |
| 3. Extract and qualify | `extractors/*` in child processes, then `evidence/gateway.py` | Promoted evidence and provenance | `JOB_TIMEOUT`, `EXTRACTION_FAILED`, `LOW_QUALITY` → review |
| 4. Build snapshot | `policy/*`, `risk/*`, `evidence/snapshot.py` | Frozen EvidenceStore (official schema, SHA-256) | Schema failure blocks automation |
| 5. Decide and validate | `decision/arbiter.py` (isolated), `decision/validator.py` | Decision document | Validator rejection → review |
| 6. Resolve | `services/review.py`, `storage/audit.py` | Published decision or review task | Reviewer action required |

The orchestrator (`orchestration/pipeline.py`) is a fixed sequence of steps in code. No model chooses steps, and a
technical failure never becomes a coverage outcome.

## 4. Components

Paths are relative to `backend/app/`.

### 4.1 Responsibilities, inputs and outputs

| Component | Responsibility | Inputs | Outputs |
|---|---|---|---|
| Client and intake layer (`frontend/`, `api/`) | Reviewer workbench (React) and HTTP API; authentication and role checks | Browser requests, bearer tokens | JSON views scoped to the caller's role |
| FastAPI and validation (`api/`, `intake/validate.py`, `services/intake.py`) | Validate submissions; idempotent intake | Multipart form JSON + files, `Idempotency-Key` | Claim, submission, artifact rows, queued job |
| Private artifact storage (`storage/objects.py`) | Store original bytes once | Validated files | Files under `<claim_id>/<artifact_id>`, SHA-256 |
| Durable job worker (`worker.py`, `services/jobs.py`) | Run the pipeline for queued claims | Leased job | Decision, review task or technical-failure record |
| Isolated extractors (`extractors/`, `sandbox.py`) | Read one artifact and propose facts | One artifact's bytes, extractor options | Untrusted proposals with locators and confidences |
| OCR and image analysis (`extractors/ocr.py`, `extractors/vision.py`, `vision/`) | Text from image-only PDF pages (optional); damage from SVG drawings; damage from photos (optional) | PDF pages, SVG, PNG/JPEG | Proposals flagged `ocr_text` or `image_damage_detection` |
| Evidence Gateway (`evidence/gateway.py`) | The only component that promotes proposals to evidence | Proposals, artifact manifest, run generation | Evidence records; recorded rejections |
| EvidenceStore and provenance (`evidence/snapshot.py`, `evidence/provenance.py`) | Freeze the evidence; bind each item to its source | Promoted evidence, findings, clauses | Canonical snapshot + SHA-256; provenance sidecar |
| Policy engine (`policy/`) | Bind the claim to a pinned policy; select applicable clauses | `policy_id`, incident type, evidence | Policy binding, clause citations, BM25 ranks (recorded) |
| Fraud and consistency engine (`risk/`) | Cross-check facts; score risk; decide materiality (ADR-0002) | Evidence, clause rules | Findings with materiality; heuristic fraud score |
| Blind deterministic arbiter (`decision/arbiter.py`) | Decide coverage and route | Canonical snapshot bytes only | Proposed decision with typed assertions and citations |
| Independent validator (`decision/validator.py`) | Re-check the decision with separate code | Decision, snapshot, provenance, trusted registry | Accept, or reject with codes |
| PostgreSQL persistence (`storage/`, `migrations/`) | Durable state | All records above | Append-only decisions, review actions, audit events |
| Human-review workflow (`services/review.py`) | Queues and reviewer decisions | Review tasks, reviewer actions | New review-action rows; the automated decision is never edited |
| Audit and traceability (`storage/audit.py`, `reporting/`) | Hash-chained audit log; evidence graph; audit kit | Events from every step | Verifiable chain (`/audit/verify`), graph (`/claims/{id}/evidence-graph`) |

### 4.2 Dependencies, boundaries and failure behaviour

| Component | Depends on | Security boundary | Failure behaviour |
|---|---|---|---|
| Client and intake layer | API only (same-origin `/api` proxy) | Bearer token; five roles (`submitter`, `reviewer`, `investigator`, `auditor`, `admin`); unauthorised claim access returns 404 | Named error codes; never echoes input |
| FastAPI and validation | PostgreSQL, object store | Type from magic bytes, not filename; SVG/PDF active content rejected; ≤ 12 files, ≤ 15 MiB per file, ≤ 50 MiB per claim; rate limits; account lockout | `422`, `409`, `413`, `429` with codes; nothing persisted on rejection |
| Private artifact storage | Local filesystem under `var/` | Server-generated keys; write-once (`O_EXCL`), mode 0600; hash verified on every read; unreachable from the arbiter | Hash mismatch is an error; orphan files possible after a failed transaction |
| Durable job worker | PostgreSQL | Lease (`FOR UPDATE SKIP LOCKED`), heartbeat and fencing: a worker that lost its lease cannot publish | Retries with backoff (3 attempts), then `dead` + technical-failure record + review task |
| Isolated extractors | Python standard library, pypdf, defusedxml, optional ONNX Runtime/RapidOCR | Child process (`python -I`), scrubbed environment, `RLIMIT_CPU`, `RLIMIT_FSIZE=0`, audit hook denying file, network and process access; generation token | Deadline kill → `JOB_TIMEOUT`; exceptions → `EXTRACTION_FAILED`; both route to review |
| OCR and image analysis | RapidOCR 3.x; pinned YOLO26s ONNX file | Engines loaded before lockdown; model SHA-256 checked before loading; input and output validation | Off by default. `ocr_unavailable`, `MODEL_UNAVAILABLE`, low-quality input → review, never a crash |
| Evidence Gateway | Artifact manifest, field allowlists | Checks run generation, claim scope, artifact hash, source type, field allowlist and value types | Rejections recorded with a reason; an evidence ID seen with conflicting values is withdrawn, never resolved by picking one |
| EvidenceStore and provenance | Official schema `contracts/evidence-store.schema.json` | Snapshot is immutable; every consumer recomputes its SHA-256; provenance is kept out of the arbiter's input | Schema or hash failure blocks the automatic path |
| Policy engine | `configs/policy-rules.yaml`, synthetic contract | Registry built from SHA-256-pinned repository files; uploads cannot add or change clauses | Unknown policy or unresolved binding → human review |
| Fraud and consistency engine | `configs/fraud-rules.yaml` | Deterministic rules; scores are risk indicators, not proof | Missing risk inputs give fraud status `unavailable` (shown as "unknown"), not "low", unless the available signals already reach medium risk |
| Blind deterministic arbiter | Standard library and `app.domain` only | Separate process; no file, database or network access (tested statically and at runtime) | Unusable snapshot → `undetermined` + human review |
| Independent validator | Trusted registry, provenance sidecar | Never imports the arbiter; checks typed values (L0 integrity, L1 existence, L2 coherence, L3 support, route safety) | Any violation → decision not published; claim goes to review |
| PostgreSQL persistence | PostgreSQL 16, Alembic `0001` | Append-only triggers on decisions, review actions and audit events | Transactions roll back together with their audit events |
| Human-review workflow | Review tasks, snapshot | Queue by role; segregation of duties (no review of own claim); optimistic concurrency; overrides need a reason of ≥ 20 characters and valid citations | `409 version_conflict`, `403 own_claim`, `422 citation_invalid` |
| Audit and traceability | PostgreSQL | One global hash chain under an advisory lock; payloads hold codes, IDs and digests, not claim content | `/audit/verify` reports the first broken event |

## 5. Decision rules in the arbiter

First match wins (`decision/arbiter.py`):

1. Unusable snapshot or unresolved policy binding → `undetermined`, human review.
2. Material contradiction → `undetermined`, fraud review (clause C-04).
3. Missing required evidence (C-03) → `undetermined`, human review.
4. Unreliable evidence, unassessed or elevated risk → `undetermined`, human or fraud review.
5. Applicable exclusion with low risk → `not_covered`, automatic.
6. Applicable coverage, verified amounts and low risk → `covered`, automatic; amount = repair total − deductible
   (C-05).
7. Anything else → `undetermined`, human review.

An automatic route is published only if the validator accepts it.

## 6. Optional extractors

Both are disabled by default and change nothing unless enabled.

| Extractor | Flag | Effect on the claim |
|---|---|---|
| OCR (RapidOCR 3.x) | `VERICLAIM_OCR_ENGINE=rapidocr` (after `make setup-ocr`) | Facts read by OCR carry the `ocr_text` flag; the claim goes to human review. An OCR value can never authorise an automatic payment |
| Raster damage detector (YOLO26s ONNX) | `VERICLAIM_RASTER_DETECTOR=relu_yolo26s_o2m` + pinned model file | Supporting evidence only. Uncertain (< 0.50) or absent detections send a coverage decision to human review with fraud weight 0 |

Details: [OCR](../ocr.md), [raster detector](../vision-raster-detector.md).

## 7. Specification items not implemented

| V6.1 specification | Implemented instead | Production work |
|---|---|---|
| S3-compatible object storage (MinIO) | Local filesystem store with the same key and hash rules | Object storage with server-side encryption |
| OIDC with MFA | Local accounts, scrypt hashes, opaque bearer tokens | Identity provider, MFA, token refresh |
| Malware scanning and quarantine | Type, structure and active-content checks | Antivirus/CDR stage |
| OS-level sandbox | Process isolation with audit hooks and resource limits | Containers or seccomp, no-network namespaces |
| Separate migration and runtime database roles | One development role | Least-privilege roles; off-site copy of the audit chain head |
| Encryption at rest, tested backups | Not implemented; recovery procedure documented only | Encrypted storage; restore tests |
| Sealed held-out evaluation set (B-15) | Four official cases + adversarial and generalisation tests | Realistic held-out claims |
| Audio extractor, output letter | Not implemented | – |

## 8. Design evolution

The two diagrams below are earlier iterations, kept for reference. They are **not** the implemented system.

![Earlier functional architecture](diagrams/earlier-functional-architecture.png)

*Figure 4. Earlier functional architecture. Replaced: MinIO by private filesystem storage; police reports are not a
supported input; damage analysis became SVG analysis plus an optional ONNX detector; the Evidence Gateway and the
frozen snapshot were added.*

![Earlier secure architecture V6](diagrams/earlier-secure-architecture-v6.png)

*Figure 5. Earlier draft of the secure architecture V6 (target state). OIDC with MFA, malware scanning and
quarantine, encryption at rest, MinIO and tested backups are shown but not implemented. Figure 2 is the accurate
version.*

## 9. Architecture decision records

| ADR | Decision |
|---|---|
| [0001](../adr/0001-implementation-stack.md) | Implementation stack |
| [0002](../adr/0002-materiality-of-contradictions.md) | Materiality of contradictions |
| [0003](../adr/0003-persistence-api-auth.md) | Persistence, API and authentication |
| [0004](../adr/0004-damage-model-training-and-inference.md) | Damage-model training and inference |
