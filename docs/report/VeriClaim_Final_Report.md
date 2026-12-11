<div class="cover">
<img class="logo" src="assets/figures/axa_logo.jpg" alt="AXA logo">
<div class="cover-title">VeriClaim</div>
<div class="cover-sub">Evidence-driven adjudication of motor insurance claims</div>
<div class="cover-rule"></div>
<table class="cover-meta">
<tr><td>Event</td><td>HackShield Graduate Hackathon 2026</td></tr>
<tr><td>Track</td><td>Data &amp; AI</td></tr>
<tr><td>Team</td><td>Admins7</td></tr>
<tr><td>Members</td><td>Abdelali Saadali<br>Irfan Wahyudi</td></tr>
<tr><td>Submission date</td><td>10 December 2026</td></tr>
<tr><td>Document</td><td>Final technical report, version 1.0</td></tr>
</table>
</div>

<div class="toc" markdown="1">

## Contents

<ol class="toclist"><li>1. Executive summary</li><li>2. Project description</li><li>3. System architecture</li><li>4. Technical implementation</li><li>5. Data and models</li><li>6. Security and governance</li><li>7. Demonstration of the four official cases</li><li>8. Experimental results and evaluation</li><li>9. Limitations and challenges</li><li>10. Future improvements</li><li>11. Conclusion</li><li>Appendix A: Test evidence</li><li>Appendix B: Additional screenshots</li><li>Appendix C: Model metrics and technical details</li></ol>

</div>

## 1. Executive summary

Motor claim handling combines a declaration form, photographs, repair estimates and a policy contract. Each decision
must be defensible: an insurer has to show which fact, read from which document, triggered which contract clause. Most
automation prototypes reverse this order. A language model reads everything and writes a verdict, and the
justification is reconstructed afterwards.

VeriClaim does it the other way round. Every uploaded file is treated as untrusted. Isolated extractors turn files into
typed, provenance-tagged facts. An Evidence Gateway accepts or rejects each fact, and the accepted facts are frozen in
a versioned EvidenceStore snapshot. A **blind deterministic arbiter** decides only from that snapshot and the pinned
policy registry; it never sees raw documents. An **independent validator** then re-checks every citation, clause,
calculation and route before the decision is stored. Uncertain, missing or contradictory evidence leads to human
review, never to an automatic refusal or a fraud accusation.

Principal capabilities, as implemented and tested:

- Claim intake through a FastAPI service with schema, MIME, size and idempotency checks, PostgreSQL persistence and
  private artifact storage addressed by SHA-256.
- Sandboxed extraction of forms, text and PDF repair estimates, and SVG damage drawings. Two experimental extractors,
  both off by default: OCR for scanned estimates (RapidOCR) and a raster damage detector (YOLO26s, ONNX Runtime).
- Coverage rules, exclusions and deductible arithmetic with clause citations; explainable consistency and fraud-risk
  signals with materiality, used as risk indicators only.
- Four routes: covered or not covered (automatic), human review and fraud review. Every route has an explanation, an
  evidence graph and an append-only audit trail.
- A React and TypeScript reviewer interface (claims overview, decision view, review queue, evidence graph).

All four official synthetic claims reach their expected outcome (Section 7). The final regression run is reported in
Section 8.1.

## 2. Project description

A motor claim moves through four steps: declaration, evidence collection, coverage assessment and settlement. The
expensive and risky part is assessment. A handler must check that the incident falls within the policy period, that the
event type is covered, that no exclusion applies, that the estimate matches the declared damage, and that the
documents are consistent with each other.

Three properties are required for any automation of this step:

1. **Explainability.** A decision must state its reasons in terms of contract clauses and observed facts.
2. **Traceability.** Every fact must point to a source artifact (file hash, page, line or region) and every decision to
   the exact policy version and rules used, so that an auditor can replay it.
3. **Safe failure.** When evidence is missing, unreadable or contradictory, the system must stop and ask a human. It
   must not guess, and it must not treat missing evidence as fraud.

VeriClaim is designed around these three properties. Automation is applied only where the evidence is complete,
consistent and read by a trusted extractor; everything else is routed to people with a prepared case file.

## 3. System architecture

### 3.1 Functional architecture

<figure class="wide"><img src="assets/figures/arch-functional.png" alt="Functional technical architecture">
<figcaption>Figure 1. Functional technical architecture: inputs, intake, evidence extraction, decisioning, persistence
and outputs. Original files stay in private artifact storage, not in PostgreSQL.</figcaption></figure>

The system is organised in five stages (Figure 1):

- **Inputs.** Claim form (JSON), damage photos or SVG drawings, repair estimate (PDF, text or scanned PDF) and the
  insurance contract, plus the reviewer working through the review portal.
- **Intake and orchestration.** The FastAPI service validates the submission against the official schema, checks file
  types and sizes, enforces idempotency, stores original bytes under opaque SHA-256 keys and creates a persisted
  processing job that a worker picks up asynchronously.
- **Evidence extraction.** Document and field extraction, optional OCR, SVG damage analysis, optional PNG/JPEG
  inference and policy clause retrieval (BM25 over the pinned policy registry). All outputs are untrusted proposals
  until they pass the Evidence Gateway.
- **Decisioning.** Coverage and policy rules, consistency and fraud signals, the blind arbiter and the independent
  validator produce one of four routes.
- **Persistence and outputs.** PostgreSQL stores claims, jobs, evidence, snapshots, decisions, review actions and
  audit events; the API and reviewer dashboard expose the case dossier and the audit trail.

### 3.2 Secure architecture

<figure class="wide"><img src="assets/figures/arch-secure-v6.png" alt="Secure technical architecture V6">
<figcaption>Figure 2. Secure technical architecture (V6): trust zones from the untrusted client to the trusted decision
core. Process isolation is application-level (audit hooks and resource limits), not an OS sandbox; recovery
procedures are documented but not verified.</figcaption></figure>

Figure 2 shows the same system as five trust zones separated by explicit boundaries. Data only flows left to right,
and each boundary narrows what the next zone can see: the client sees only its own claim outcome; workers see one
artifact and cannot write to the database or open the network; the decision core sees only validated facts.

### 3.3 Claim processing workflow

<figure class="wide"><img src="assets/figures/workflow.png" alt="Claim processing workflow">
<figcaption>Figure 3. Claim processing workflow from submission to resolved decision. "Safe file checks" are type,
size, structure and content-safety checks (for example SVG sanitisation and PDF limits); no antivirus engine is
integrated.</figcaption></figure>

The workflow (Figure 3) has six steps: submit, validate and store, extract and qualify evidence, build the frozen
snapshot, decide and validate, and resolve. On the automatic path the validated decision is stored and published with
its explanation. On the review path a task is placed in the reviewer queue; a reviewer with the dedicated role can
approve, deny or request more information. Every action is written as an append-only audit event.

## 4. Technical implementation

| Component | Implementation |
|---|---|
| API | FastAPI, Pydantic v2, uvicorn. Bearer tokens stored as SHA-256 digests, scrypt password hashes, role checks per route, rate limits, idempotency keys, uniform error responses that do not reveal whether a claim exists |
| Frontend | React and TypeScript (Vite): claims overview, new-claim form, decision view, review workspace, evidence graph |
| Database | PostgreSQL 16, SQLAlchemy 2, Alembic migrations; claims, submissions, artifacts, jobs, evidence snapshots, decisions, review tasks, audit events |
| Artifact storage | Private filesystem store with opaque keys derived from claim and artifact identifiers; bytes verified against SHA-256 on read; never served directly to clients |
| Extractors | Run in a separate Python process (`python -I`), scrubbed environment, CPU and file-size limits, deadline, audit hook that denies file access outside code roots, sockets, subprocesses and directory creation |
| Evidence Gateway | Allow-list of fields per source type with value validators, rejection of conflicting duplicates, fail-closed fields, provenance sidecar (artifact hash, locator, extractor version) |
| EvidenceStore | Versioned, immutable snapshot of accepted evidence; the only input to decisioning |
| Policy engine | Pinned policy registry (clauses with hashes); eligibility, period, event type, exclusions, deductible and ceiling arithmetic with clause citations |
| Fraud and consistency engine | Explainable rules (amount mismatch, document before incident, damage-zone conflict, unreadable evidence, injected instructions). Each finding has a materiality class; risk is a noisy-or of configured weights. A risk indicator, never proof |
| Blind arbiter | Deterministic function run in an isolated subprocess; receives the canonical snapshot and policy only |
| Independent validator | Separate code path: rejects malformed or duplicate citations, clauses not in the bound contract, quotes not present verbatim, wrong arithmetic and unsafe routes (L0–L3 checks) |
| Human review | Review tasks with role separation (a submitter cannot review their own claim); approve, deny or request information; every action is audited |
| Audit trail | Append-only, hash-chained audit events per claim; decision trace and evidence graph available as JSON, DOT or Markdown to staff roles |

Decision logic is deliberately not a language model. Models are used only as extractors, and their outputs go
through the same gateway as any other untrusted input.

## 5. Data and models

### 5.1 Official synthetic claim fixtures

The four official claims CLM-SYN-001 to CLM-SYN-004, their contracts and expected outcomes are the acceptance tests of
the system. Their files are hash-verified before every test run (`make verify-fixtures`). Additional generated claims
are used for adversarial, isolation and generalisation tests; they are never used to tune rules on the official
cases.

### 5.2 VehiDE and the detector comparison

VehiDE is a public vehicle-damage detection dataset with seven classes (broken lamp, missing part, dent, tear,
puncture, scratch, broken glass). Only its official validation file was extracted and used, as a **held-out test
set**: 2,322 images and 6,029 annotated boxes. No training, fine-tuning, threshold selection or model selection was
done on it. Images are kept outside the Git repository and are not redistributed.

Two published YOLO-family detectors were compared under one protocol, with our own ONNX Runtime adapter and harness:
identical images, letterbox 640, per-class NMS at IoU 0.7, COCO 101-point AP, a fixed 0.25 operating threshold chosen
before the run, 1,000 paired image-bootstrap resamples, and CPU latency after warm-up.

| Metric | YOLO26s | YOLO11n |
|---|---|---|
| mAP50 | **49.6 %** [48.0, 51.5] | 44.1 % [42.6, 45.9] |
| mAP50-95 | **31.8 %** | 27.5 % |
| Precision @0.25 | 52.2 % | 52.5 % |
| Recall @0.25 | **43.1 %** | 33.4 % |
| F1 @0.25 | **47.2 %** | 40.8 % |
| Latency p50 / p95 (ms, CPU, 4 threads) | 127 / 164 | **70 / 100** |

<p class="tcap">Table 1. Detector comparison on the VehiDE held-out split (2,322 images). Brackets: 95 % bootstrap
intervals. Paired difference in mAP50: +5.5 points, 95 % CI [+4.4, +6.8].</p>

YOLO26s is ahead on every class and on every accuracy metric; YOLO11n is about 1.8 times faster and slightly better
calibrated. YOLO26s was selected as the experimental raster detector.

### 5.3 Runtime and OCR

- **ONNX Runtime 1.23.2** runs all models on CPU. Model files are verified against a pinned SHA-256 before loading
  and are loaded from the verified bytes. No PyTorch or Ultralytics code runs in the application.
- **RapidOCR 3.10** (PP-OCRv6 multilingual models, Apache-2.0) reads image-only PDF pages. The PDF text layer is always
  read first; OCR runs only on pages without text.

### 5.4 What is experimental

| Capability | Status |
|---|---|
| Form, text and PDF estimate extraction, SVG damage analysis, policy rules, fraud signals, arbiter, validator, review, audit | Implemented, default, tested |
| OCR fallback (`VERICLAIM_OCR_ENGINE=rapidocr`) | Experimental, off by default; OCR-read documents always go to human review |
| PNG/JPEG damage detection (`VERICLAIM_RASTER_DETECTOR`) | Experimental, off by default; supporting evidence only; cannot establish coverage, payout or fraud |
| RF-DETR training kit for Google Colab | Prepared and tested on smoke data; **full training was not completed** and no RF-DETR model is used |

## 6. Security and governance

### 6.1 Implemented controls

| Principle | How it is implemented |
|---|---|
| Zero Trust | Every upload, every extracted value and every model output is untrusted until the Evidence Gateway accepts it. Prompt-like instructions found in documents are flagged and never parsed as fields |
| Least privilege | Extractor processes cannot open files outside code roots, create directories, open sockets or start subprocesses; the arbiter runs in its own process with a scrubbed environment; client roles cannot see fraud triage, citations or internal payloads |
| Input validation | Official JSON Schema, MIME and real-format checks, size and pixel limits, SVG sanitisation with DTDs and entities forbidden, PDF page and image limits, safe filenames |
| Process isolation | Separate interpreter (`-I`), resource limits (CPU time, no file writes), hard deadlines with named failure states (`JOB_TIMEOUT`, `EXTRACTION_FAILED`) |
| Evidence provenance | Every fact records artifact SHA-256, locator (page, line, region), extractor identity and version, quality flags and confidence |
| Immutable decision history | Evidence snapshots and decisions are written once; corrections create new versions; audit events are append-only and hash-chained |
| Independent validation | A separate validator rejects any decision with invalid citations, clauses outside the bound contract, non-verbatim quotes, arithmetic errors or unsafe routes |
| Role-based access | Submitter, reviewer, investigator and administrator roles; a submitter cannot review their own claim; staff-only evidence graph |
| Fail-secure behaviour | Any extractor failure, timeout, unreadable document or invalid model output removes the claim from the automatic path. No component failure can produce an automatic payment |
| Human oversight | Ambiguous, uncertain and contradictory cases go to human or fraud review with the evidence prepared. Fraud signals are explainable risk indicators and never an accusation; protected attributes are never used |

### 6.2 Required before production

- OS-level sandboxing of extractors (containers with seccomp profiles, or gVisor); the current isolation is
  application-level.
- Separate PostgreSQL roles with least-privilege grants for API, worker and migrations; the prototype uses one role.
- TLS termination, an OIDC identity provider and MFA for staff; the prototype uses local bearer tokens.
- Encryption at rest for artifact storage, managed secrets, and verified backup and restore.
- Malware scanning of uploads and centralised monitoring with alerting.

## 7. Demonstration of the four official cases

| Claim | Decision | Route | Amount | Why |
|---|---|---|---|---|
| CLM-SYN-001 | Covered | Automatic | €1,550 | Valid policy and period, covered event, consistent estimate and damage evidence; amount = estimate minus deductible, within the ceiling |
| CLM-SYN-002 | Undetermined | Human review | – | The repair evidence needed to assess the amount is missing. Missing evidence is not fraud: no fraud score is computed (risk "unknown") and the claim goes to a human |
| CLM-SYN-003 | Undetermined | Fraud review | – | Material date and amount contradictions between the declaration and the documents, each linked to its evidence (risk score 0.80). Sent to an investigator; no accusation is made |
| CLM-SYN-004 | Not covered | Automatic | – | Exclusion C-02 applies to the declared circumstances. An exclusion is a coverage outcome, not a fraud signal |

<p class="tcap">Table 2. Outcomes of the four official claims through the API and worker.</p>

<figure><img src="assets/figures/01-claims-overview_a.png" alt="Claims overview">
<figcaption>Figure 4. Claims overview in the reviewer interface after submitting the four official claims (four earlier
synthetic test claims are also listed).</figcaption></figure>

<figure><img src="assets/figures/03-claim-001-covered_a.png" alt="CLM-SYN-001 part a">
<figcaption>Figure 5(a). CLM-SYN-001: covered, automatic, €1,550; decision summary and explanation.</figcaption></figure>

<figure><img src="assets/figures/03-claim-001-covered_b.png" alt="CLM-SYN-001 part b">
<figcaption>Figure 5(b). CLM-SYN-001 (continued): cited evidence and policy clauses.</figcaption></figure>

<figure><img src="assets/figures/05-claim-003-fraud-review_a.png" alt="CLM-SYN-003 part a">
<figcaption>Figure 6(a). CLM-SYN-003: undetermined, fraud review; the decision summary.</figcaption></figure>

<figure><img src="assets/figures/05-claim-003-fraud-review_b.png" alt="CLM-SYN-003 part b">
<figcaption>Figure 6(b). CLM-SYN-003 (continued): material contradictions with their evidence.</figcaption></figure>

<figure><img src="assets/figures/05-claim-003-fraud-review_c.png" alt="CLM-SYN-003 part c">
<figcaption>Figure 6(c). CLM-SYN-003 (continued): applicable policy clauses and trace.</figcaption></figure>

CLM-SYN-002 and CLM-SYN-004 are shown in Appendix B (Figures B3 and B4).

<figure><img src="assets/figures/08-evidence-graph_a.png" alt="Evidence graph part a">
<figcaption>Figure 7(a). Evidence graph for CLM-SYN-001: decision, rules, evidence and source references.</figcaption></figure>

<figure><img src="assets/figures/08-evidence-graph_b.png" alt="Evidence graph part b">
<figcaption>Figure 7(b). Evidence graph (continued): source artifacts with integrity metadata.</figcaption></figure>

## 8. Experimental results and evaluation

### 8.1 Automated tests

The final regression run was executed on 10 December 2026 with `make test` (fixture hash verification, then the full
pytest suite including PostgreSQL integration tests, with coverage), on Python 3.13.16 and macOS (Intel Core i7-9750H).

| Run | Result |
|---|---|
| Final full suite (`make test`, working tree at commit `1bba1d8`) | **561 passed, 0 failed, 0 skipped**, 251.75 s |
| Line and branch coverage of `backend/app` | **89 %** (4,412 statements, 387 missed; 1,086 branches, 155 partial) |
| Official fixtures | 13 files, all SHA-256 verified before the run |

<p class="tcap">Table 4. Final automated test results. Earlier runs during development reported 542 passed with 7
skipped and 88 % coverage (before the OCR and detector tests could run, Figure A1), then 559 passed and 89 %. Those
were earlier states of the code and are superseded by this run; the figures are not combined.</p>

The suite contains unit tests, contract tests against the official schema, security tests (validator rejections,
tampering, sandbox denial), end-to-end tests of the four official claims, adversarial and generalisation tests, API and
database integration tests (including concurrency and idempotency) and training-kit tests. The experimental OCR and
detector tests use the real engines inside the real extractor sandbox.

### 8.2 Decision outcomes, review rate and latency

The four official claims were run three times through the full pipeline with isolated processes
(`python -m app.cli run-cases`), with no external API call and no cost.

| Claim | Decision | Route | Amount | Fraud risk (score) | Clauses cited | Validator | Latency |
|---|---|---|---|---|---|---|---|
| CLM-SYN-001 | covered | automatic | €1,550 | low (0.00) | C-01, C-05 | passed | 771 ms |
| CLM-SYN-002 | undetermined | human review | – | unknown (not scored) | C-03 | passed | 484 ms |
| CLM-SYN-003 | undetermined | fraud review | – | high (0.80) | C-04, C-01 | passed | 733 ms |
| CLM-SYN-004 | not covered | automatic | – | low (0.00) | C-02 | passed | 490 ms |

<p class="tcap">Table 5. Decision outcomes of the official claims (final run). All four match the expected results.</p>

- **Outcome accuracy:** 4 of 4 official claims correct. This is an acceptance test, not a statistical accuracy estimate.
- **Review rate:** 2 of 4 claims (50 %) go to a person: one human review, one fraud review. The rate reflects the
  design of the official cases, not a production mix.
- **Latency:** mean 620 ms per claim, maximum 771 ms, mostly process start-up for the isolated extractors and arbiter.
  A full CLI run of all four claims took 3.0 to 3.5 s wall-clock over three runs. Four cases do not support a p95
  estimate. With the experimental extractors on, OCR adds about 5 to 6 s per scanned document and the detector about
  1 s per photo.

### 8.3 Fraud-risk evaluation

There is no labelled fraud data in the challenge material, so no precision or recall for fraud can be claimed. The
fraud engine was instead tested for **safety properties**:
- An adversarial suite of 54 tests (prompt injection, out-of-domain documents, failing components, unrecognised
  documents, protected attributes). This suite found four defects in the decision engine, all fixed with regression
  tests.
- Image-isolation property tests: no image finding can change a decision except towards review.
- Fairness checks: protected attributes never change the route.

The weights in the fraud configuration are hand-set and **not calibrated**. The score must be read as an ordering of
review priority, not as a probability.

### 8.4 Detector

See Table 1 and Appendix C. Every VehiDE test image contains damage, so the **false-positive rate on undamaged
vehicles has not been measured**. At the 0.25 threshold, YOLO26s produces 0.95 false boxes per damaged image and finds
at least one correct box on 80.4 % of images. Dent, tear and scratch remain weak (AP50 about 0.30). In the product,
detections below 0.50 confidence, or no detection, send the claim to human review.

### 8.5 OCR

The real RapidOCR engine was run inside the real extractor sandbox on 20 generated French repair estimates, each
scanned at three qualities (clean 150 dpi, 75 dpi, and degraded with rotation, blur and JPEG compression): 60 runs.

| Field | Clean | 75 dpi | Degraded | Text-layer upper bound |
|---|---|---|---|---|
| Amount | 20/20 | 20/20 | 20/20 | 20/20 |
| Date | 15/20 | 15/20 | 15/20 | 15/20 |
| Reference | 20/20 | 20/20 | 20/20 | 20/20 |
| Document kind | 20/20 | 20/20 | 20/20 | 20/20 |
| Injected instruction detected | 20/20 | 20/20 | 20/20 | 20/20 |

<p class="tcap">Table 3. OCR field accuracy (correct out of 20). The 5 missing dates use the dd-mm-yyyy format, which
the parser does not support; they are reported missing, never guessed.</p>

OCR added no error over the text layer on these documents. Median time was 5.3 to 6.2 s per document (maximum 13.3 s).
The documents are synthetic and cleanly typeset; **handwriting and photographed paper documents have not been
evaluated**. Line confidence stayed high even on misread text, so confidence alone cannot detect OCR errors. For this
reason OCR-derived values can inform a reviewer but never authorise an automatic payment.

### 8.6 Known weaknesses observed

- The detector misses 59–64 % of dents, tears and scratches at the 0.25 threshold.
- The date parser does not support dd-mm-yyyy.
- A race between identical concurrent submissions returned 409 instead of a replay; found, fixed and covered by a
  deterministic test.
- Clause retrieval uses BM25 over a small registry; a dense-retrieval variant gave no measurable gain (MRR 0.817 in
  both cases) and was not adopted.

## 9. Limitations and challenges

- **Fraud-score calibration.** Hand-set weights and no labelled data; the score orders review priority only.
- **Image detection.** Trained on one public dataset; weak on dents, tears and scratches; false positives on undamaged
  vehicles unmeasured; low-resolution photos give low-confidence detections.
- **Low-confidence predictions.** Below the 0.50 threshold a detection is treated as uncertain and the claim goes to
  review. This is safe but raises review load.
- **OCR.** Evaluated on synthetic typeset documents only; handwriting, stamps, tables and photographed paper are untested.
- **Isolation.** Extractor isolation is application-level (audit hooks and resource limits). A production deployment
  needs OS-level sandboxing.
- **Database permissions.** A single database role in the prototype; production needs separate least-privilege roles.
- **Backup and recovery.** Procedures are documented but a restore has not been verified.
- **Licensing.** The YOLO26s weights carry the AGPL-3.0 licence and were trained on VehiDE, whose images have unclear
  redistribution rights. The detector is therefore off by default and limited to research. Production use requires a
  licence decision or retraining on licensed data with a permissively licensed architecture.

## 10. Future improvements

1. Retrain a damage detector on licensed data with the prepared RF-DETR kit (Apache-2.0), and measure false positives
   on undamaged vehicles.
2. Choose detector operating thresholds on a separate validation split; never on the test split.
3. Calibrate fraud weights on labelled historical claims, with a fairness review.
4. Add OCR evaluation on real scans and photographed documents; support more date formats.
5. OS-level sandboxing, separate database roles, OIDC with MFA, encryption at rest, verified backup and restore.
6. A reviewer study using the built-in audit kit to measure agreement between the system and human handlers.

## 11. Conclusion

VeriClaim automates the part of motor claim handling that can be automated safely: complete, consistent claims read by
trusted extractors are decided in seconds, with an explanation that cites both the evidence and the contract. All other
claims reach a person with the case file prepared. Integrity comes from the architecture rather than from model
accuracy: untrusted inputs pass a gateway, decisions are made blind from a frozen snapshot, a second component
validates every decision, and every step is recorded. The experimental OCR and image detection extend what the system
can read without weakening this guarantee, because neither can authorise a payment on its own.

<div class="appendix" markdown="1">

## Appendix A: Test evidence

<figure><img src="assets/figures/10-automated-tests_a.png" alt="Automated tests">
<figcaption>Figure A1. Terminal capture of an earlier full `make test` run (542 passed, 7 skipped, 88 % coverage).
It is superseded by the final run in Section 8.1 and kept as visual evidence of the test harness.</figcaption></figure>

<figure><img src="assets/figures/09-security-tests_a.png" alt="Security tests">
<figcaption>Figure A2. Focused security and evidence tests (83 passed): validation, tampering, isolation and evidence
graph. API authorisation tests run in the full suite and are not shown individually.</figcaption></figure>

| Test group | Purpose |
|---|---|
| `tests/unit` | Extractors, gateway, rules, materiality, OCR (fake and real engine), raster detector, evidence graph, audit kit |
| `tests/contracts` | EvidenceStore and decision documents against the official JSON schema |
| `tests/security` | Validator rejections (forged citations, non-verbatim quotes, wrong arithmetic, unsafe routes), sandbox denial, input attacks |
| `tests/e2e` | The four official claims end to end, isolated processes |
| `tests/generalization` | Adversarial suite (54), image-isolation property (24 claim settings × 5 detector outcomes), materiality generalisation |
| `tests/integration` | API and PostgreSQL: roles, claimant view, idempotency and race conditions, review actions, audit chain |
| `tests/training` | Benchmark adapter, metrics, Colab notebook integrity |

<p class="tcap">Table A1. Composition of the test suite.</p>

## Appendix B: Additional screenshots

<figure><img src="assets/figures/02-new-claim_a.png" alt="New claim form">
<figcaption>Figure B1. New-claim form and upload controls.</figcaption></figure>

<figure><img src="assets/figures/07-review-workspace_a.png" alt="Review workspace">
<figcaption>Figure B2. Review queue and task details. The submitting administrator cannot review their own submission.</figcaption></figure>

<figure><img src="assets/figures/04-claim-002-human-review_a.png" alt="CLM-SYN-002">
<figcaption>Figure B3. CLM-SYN-002: undetermined, human review, missing repair evidence.</figcaption></figure>

<figure><img src="assets/figures/06-claim-004-not-covered_a.png" alt="CLM-SYN-004">
<figcaption>Figure B4. CLM-SYN-004: not covered, automatic, exclusion C-02.</figcaption></figure>

<figure><img src="assets/figures/15-fraud-explanation_a.png" alt="Fraud explanation">
<figcaption>Figure B5. CLM-SYN-003 explanation and heuristic risk signals. The signals are indicators, not proof of fraud.</figcaption></figure>

<figure><img src="assets/figures/07-review-action_a.png" alt="Reviewer action">
<figcaption>Figure B6. A reviewer with the dedicated role requests a repair estimate on a synthetic claim.</figcaption></figure>

<figure><img src="assets/figures/08-review-audit_a.png" alt="Audit history">
<figcaption>Figure B7. Verified audit chain with the recorded information-request event for the same claim.</figcaption></figure>

<figure><img src="assets/figures/13-ocr-extraction_a.png" alt="OCR extraction">
<figcaption>Figure B8. OCR fallback (experimental) on an image-only synthetic French repair estimate: structured
evidence for amount, date, reference and repair zone, flagged as OCR-derived.</figcaption></figure>

The capture of the raster detector on a VehiDE photograph (`11-vehicle-damage-detection.png`) is not reproduced in
this document because redistribution rights for that photograph have not been verified. The detection record (two
"tear" boxes, scores 0.30 and 0.26, both below the 0.50 confident threshold, so the claim goes to review) is kept with
the screenshot for internal review.

## Appendix C: Model metrics and technical details

| Class (boxes) | YOLO26s AP50 / AP50-95 | YOLO11n AP50 / AP50-95 |
|---|---|---|
| broken_glass (396) | 0.818 / 0.615 | 0.773 / 0.565 |
| missing_part (448) | 0.688 / 0.496 | 0.612 / 0.432 |
| broken_lamp (458) | 0.572 / 0.332 | 0.520 / 0.287 |
| puncture (416) | 0.473 / 0.292 | 0.429 / 0.261 |
| scratch (2,377) | 0.314 / 0.172 | 0.262 / 0.136 |
| tear (963) | 0.313 / 0.178 | 0.252 / 0.138 |
| dent (971) | 0.297 / 0.139 | 0.240 / 0.108 |

<p class="tcap">Table C1. Per-class detector results on the VehiDE held-out split.</p>

| Item | Value |
|---|---|
| Other detector metrics (YOLO26s / YOLO11n) | mAP75 0.324 / 0.276; images with at least one correct box 80.4 % / 71.6 %; false boxes per image 0.95 / 0.72; ECE 0.035 / 0.010; latency p99 237 / 136 ms |
| Main confusions (YOLO26s) | dent→scratch 36, tear→puncture 26, tear→scratch 26, puncture→tear 20, scratch→dent 19 |
| Raster detector model | YOLO26s ONNX, SHA-256 `1ba9eb61…6df3`, thresholds detect 0.25, confident 0.50, NMS IoU 0.70; licence AGPL-3.0 |
| Raw comparison results | SHA-256 `2959cd71…deab6` (kept outside Git) |
| Hardware | Intel Core i7-9750H, 6 cores, macOS; Python 3.13.16; ONNX Runtime 1.23.2 |
| Extractor limits | Deadline 30 s; OCR budget 20 s, 10 pages, 25 MP per image; photos ≤ 20 MiB, ≤ 40 MP, ≥ 64 px per side |
| Third-party licences | Dependencies are permissively licensed (MIT, BSD, Apache-2.0, PSF, MPL-2.0, LGPL for psycopg). The optional YOLO26s weights are AGPL-3.0; its licence notice and conditions are in `docs/vision-raster-detector.md` |

</div>
