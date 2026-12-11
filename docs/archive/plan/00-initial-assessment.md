# VeriClaim: initial assessment and implementation plan

> **Historical document (superseded).** This plan was written during development on 9 December 2026 and is kept for
> traceability only. Names of other hackathon teams are replaced by neutral labels ("public fork A", …). Its status lines describe the project at that time, not the final state. Current status:
> [docs/progress.md](../../progress.md). References to `architecture.md` now point to
> [docs/architecture/design-specification-v6.1.md](../../architecture/design-specification-v6.1.md).

Date: 2026-12-09. Original status: proposal for team review (since implemented; see the banner above).
Inputs read in full: `architecture.md` (V6.1, 1693 lines), `AGENT_BOOTSTRAP_PROMPT.md`, and all official starter docs, schema and fixtures at `BendaoudHamza/HackShield-…@0209b9e4` (2026-12-08).

## 1. Confirmation of binding constraints

**Eight invariants (architecture §0.2):** (1) deterministic code orchestrator; (2) the arbiter receives only a frozen, validated, claim-scoped EvidenceStore; (3) evidence is immutable at decision time, with stable IDs, provenance and source hash; (4) every assertion is supported by its evidence and by clauses that apply to the bound policy version (an ID that merely exists is not enough); (5) fraud signals are never proof and only route to review; (6) failure never produces an unsafe automatic result; (7) every access is authorized and scoped; (8) every published result is reproducible and auditable.

**Official schema** (`contracts/evidence-store.schema.json`): required `claim_id, domain(auto), evidences[], fraud{score 0..1, signals: string[]}, consistency{status: consistent|ambiguous|inconsistent, issues: string[]}`. Evidence requires `evidence_id ^ev-[a-z0-9-]+$`, `source_type` ∈ form/image/pdf/audio/contract, `claim`, `confidence` 0..1. Additional properties are allowed, so the `fraud.status`, `*_evidence_ids` and structured detail extensions are schema-legal.

**Golden cases (test oracle only, never read by runtime code):**

| Case | Outcome | Route | Risk | Clauses |
|---|---|---|---|---|
| CLM-SYN-001 | covered, EUR 1550 (1850 − 300) | automatic | low | C-01, C-05 |
| CLM-SYN-002 | undetermined | human_review | unknown | C-03 |
| CLM-SYN-003 | undetermined | fraud_review | high | C-01, C-04 |
| CLM-SYN-004 | not_covered | automatic | low | C-02 |

### How general rules produce these outcomes (no claim-ID switches)

From the fixtures: all four cases share one `repair-estimate.txt` (1850 EUR, dated 2026-11-18, zone *aile avant gauche + portière avant gauche*).

| Case | Facts the pipeline will extract | Rule that fires |
|---|---|---|
| 001 | Collision on 2026-11-17, policy in force, covers `collision_damage`. Estimate 1850 = declared 1850. Estimate date ≥ incident date. Image shows damage on the left side | No material issues, fraud evaluated and low → C-01 covered; C-05 deductible 300 → **1550** |
| 002 | Collision, but **no repair estimate** among the attachments (declared amount 4200 has no documentary support). The front-bumper image shows no visible damage | Required repair evidence for a collision amount is missing → C-03. Fraud cannot be assessed without the amount evidence → `fraud.status=unavailable` → **unknown**. The image finding is recorded as an **ambiguous** issue (a low-speed impact can leave no visible damage), not as a material contradiction |
| 003 | Declared 9800 vs estimate 1850 (5.3×). **Estimate dated 2026-11-18, a week before the declared incident (2026-11-25).** Declared "major damage" vs moderate image damage | Material date and amount contradictions on inputs to the C-01 rule → `inconsistent` → C-04 **fraud_review**, high triage score. Coverage stays `undetermined`; the output contains no accusation wording |
| 004 | `mechanical_failure`, policy covers only `third_party_liability`. The estimate amount and date also contradict the form | Exclusion C-02 settles the case independently of the repair amount. Under architecture §20, contradictions on facts the deciding rule does not use are recorded as **non-material** issues and do not turn the case into a fraud case → `not_covered`, automatic, low |

**Materiality rule (general):** a contradiction is material when the contradicted fact is an input to the coverage/eligibility rule that decides the case. Non-material issues stay visible in the dossier (`consistency.issues`, with a `[non-material]` prefix and structured detail), but they do not change the official `consistency.status`. This is the one interpretation that needs team sign-off. It is written up as **ADR-0002** (proposed, below).

## 2. Inventory of the current repository

| Item | State |
|---|---|
| `/Users/mac/Desktop/AXA_Hackathon` | Contains only `architecture.md`, `AGENT_BOOTSTRAP_PROMPT.md`, two architecture PNGs and now `docs/`. **No code, no tests, not a git repository.** No teammate changes to preserve |
| Official starter | Docs, schema, 4 synthetic cases, 3 SVGs, 1 TXT estimate, policies, contract with C-01..C-05. **No code, no LICENSE** |
| Local toolchain | Python **3.10.5** (architecture targets 3.12+); pydantic 2.12, fastapi 0.135, jsonschema 4.23, rank-bm25, pymupdf, defusedxml present; **SQLAlchemy missing**; Docker installed but **daemon not running**; no `uv`, no `gh`, no `psql` |
| Failing tests | None exist |
| Missing | Everything in architecture §18 |

## 3. Reuse plan per repository

The details are in `THIRD_PARTY_NOTICES.md`. Summary of what we adapt with attribution, given the reported owner permission:

1. **public fork A `image_agent.py`** (SVG sanitize → strip text → rasterize → colour-mask damage regions). This is the only honest image modality on the synthetic SVGs. It is our biggest gain on the 20-point multimodal criterion. Our upgrade: run it in a subprocess with a deadline, emit `image_region` bounding boxes as typed attributes, and label it "synthetic SVG analysis, not trained CV".
2. **public fork A `estimate_agent.py`** instruction-line sanitizer and label/value patterns. Our upgrade: Decimal amounts, line spans as provenance, injection lines recorded as evidence (CT-013).
3. **public fork B `citations/validator.py`** L1/L2 structure. Our upgrade: L3 recomputes from the **trusted policy registry** with its own predicates and imports nothing from the arbiter. A static test enforces this.
4. **public fork C `extract.py`** subprocess runner (scrubbed env, kill on deadline). Our upgrade: a generation token so a late result cannot be committed after the deadline.
5. **public fork D** evaluation method (joint accuracy, dangerous-automatic count, Wilson and bootstrap CIs, code fingerprint). We implement it on our own held-out generator and our own labels.
6. **public fork E / public fork F / public fork G / public fork H / public fork I**: ideas only (typed stage trace, stage timers, provider interface, BM25 → optional dense, reviewer UI layout).
7. **public fork J** (`1427b3b8`): idea only. We take its split between data errors (no retry) and transient errors (bounded retry), and record failure kind in the trace. We reject its "send violations back to the arbiter and retry" loop.

## 4. P0 / P1 / P2 backlog

Owner placeholders: **A** backend/platform, **B** data and evidence, **C** ML/extraction, **D** decision (arbiter), **E** security/QA (validator, eval). The arbiter (D) and the validator (E) need different owners (architecture §14.2).

| ID | Pri | Item | Module(s) | Owner | Acceptance tests | Depends | Size |
|---|---|---|---|---|---|---|---|
| B-01 | P0 | Repo skeleton, pyproject, Makefile, CI (ruff, mypy, pytest), vendored official fixtures + checksum test | root, `contracts/`, `data/` | A | fixtures-unchanged test | – | S |
| B-02 | P0 | Domain models: official EvidenceStore (Pydantic mirror + jsonschema check), proposals, snapshot, decision, error taxonomy | `domain/` | B | CT-001 | B-01 | M |
| B-03 | P0 | Form extractor | `extractors/form.py` | C | form unit tests | B-02 | S |
| B-04 | P0 | TXT/PDF estimate extractor + injection sanitizer | `extractors/document.py` | C | CT-013, CT-014 (txt/pdf) | B-02 | M |
| B-05 | P0 | Evidence gateway + provenance + canonical snapshot hash | `evidence/` | B | CT-002, CT-003, CT-020, CT-022 | B-02 | M |
| B-06 | P0 | Trusted policy registry, clause parser (C-01..C-05 + hashes), effective-date binding, BM25, Decimal amounts | `policy/` | D | CT-007, CT-019, fixture tests | B-02 | M |
| B-07 | P0 | Consistency + fraud triage rules with materiality and an explicit status | `risk/` | B | CT-009..CT-012 | B-05, B-06 | M |
| B-08 | P0 | Blind arbiter (pure) + static import-denial test | `decision/arbiter.py` | D | CT-004 | B-05 | M |
| B-09 | P0 | Independent validator (L1 existence, L2 integrity, L3 typed support, recomputation from the registry) | `decision/validator.py` | E | CT-005, CT-006, CT-008, CT-019 | B-06 | M |
| B-10 | P0 | Deterministic pipeline + typed stage trace + offline CLI (`make demo`) + `results/example-decision.json` | `orchestration/` | A | 4 golden E2E tests, CT-021, CT-023 | B-03..B-09 | M |
| B-11 | P0 | SVG image extractor (adapted public fork A) in a subprocess with deadline | `extractors/vision.py` | C | image tests, CT-014 (SVG) | B-02 | M |
| B-12 | P0 | PostgreSQL schema + Alembic + repositories + transactional intake + idempotency + job lease | `storage/`, `intake/` | A | CT-016, CT-017, CT-024 | B-10, Docker | L |
| B-13 | P0 | FastAPI endpoints, demo auth, RBAC, claim scoping, safe errors, rate/size limits | `api/`, `auth/` | A/E | CT-015, CT-018 | B-12 | L |
| B-14 | P0 | Review service (versioned tasks, append-only actions) + hash-chained audit events | `review/`, `observability/audit.py` | A | CT-018, audit-chain test | B-12 | M |
| B-15 | P0 | Held-out synthetic generator (sealed before tuning) + perturbations + eval report with CIs, latency p50/p95 | `eval/`, `results/` | E | eval reproducibility | B-10 | M |
| B-16 | P0 | Secret/PII scan, backup + restore drill, README, known limitations, licenses | docs, CI | E | CT-025, CT-026 | all | S |
| B-17 | P1 | Reviewer UI (React/Vite or Streamlit, team's choice) | `frontend/` | – | RBAC E2E | B-13 | L |
| B-18 | P1 | OCR fallback (PaddleOCR) for scanned PDF, measured | `adapters/ocr.py` | C | OCR benchmark | B-04 | M |
| B-19 | P1 | VehiDE CV benchmark (RF-DETR), separate from the demo path | `adapters/cv_model.py` | C | mAP report | – | L |
| B-20 | P1 | Hybrid retrieval (E5), only if recall@k improves | `policy/retrieval.py` | D | retrieval eval | B-06 | S |
| B-21 | P1 | Draft letter from verified assertions; arbiter in its own container | `decision/explanations.py`, compose | D/A | letter tests | B-10 | S |
| B-22 | P2 | Audio, VLM, graph fraud, external LLM | – | – | feature-flag tests | – | – |

**Demo critical path:** B-01 → B-02 → (B-03, B-04, B-05, B-06 in parallel) → B-07 → B-08 + B-09 → B-10 → B-11 → B-12 → B-13/B-14 → B-15 → B-16.

## 5. Module ownership and integration rules

- **Interfaces freeze first** (B-02). Every other module codes against `domain/` types only. Changing a contract requires an ADR.
- Extractors return `EvidenceProposal`. Only `evidence/gateway.py` creates `Evidence` and freezes `Snapshot`. Only `decision/validator.py` turns a proposal into a publishable decision.
- `decision/arbiter.py` may import only `domain/` and the standard library. The validator may import `domain/` and `policy/registry.py`, **never** `decision/arbiter.py`. CI enforces both rules with an AST import test.
- Branches: `feat/<module>-*`. Each PR uses the architecture §21.3 template and needs one human reviewer. Final push target: the organizer's `Hackathon_src` `team-XX` branch (blocker B-01).
- `docs/progress.md` tracks real state per requirement ID.

## 6. First milestone (M1): offline core vertical slice, no DB or API yet

**Goal:** the four official cases pass end to end through the real gate sequence (form + TXT estimate → gateway → policy → risk → frozen snapshot → blind arbiter → independent validator), offline and without keys, with the negative tests that prove the gates. Adding the DB and API next (M2) does not change these contracts.

*Sequencing note:* architecture §23.1 lists PostgreSQL second. We put it after the pure core because the Docker daemon is not running here, and a correct core is the riskiest part. No MUST requirement is relaxed: persistence is the next milestone, not dropped.

**Files to create**

```text
pyproject.toml, Makefile, .gitignore, .env.example, README.md
contracts/evidence-store.schema.json            (official, byte-identical)
data/synthetic-dataset/**, data/sample-claim/** (official, byte-identical, sha256 manifest)
backend/app/domain/{evidence,proposals,policy,decisions,errors}.py
backend/app/extractors/{base,form,document}.py
backend/app/evidence/{gateway,provenance,snapshot}.py
backend/app/policy/{registry,clauses,retrieval,coverage,amounts}.py
backend/app/risk/{consistency,fraud}.py
backend/app/decision/{arbiter,validator,explanations}.py
backend/app/orchestration/pipeline.py
backend/app/cli.py                               (python -m app.cli run-cases)
configs/{policy-rules,fraud-rules}.yaml
backend/tests/{contracts,unit,e2e,security}/...
docs/adr/0001-implementation-stack.md, docs/adr/0002-materiality-of-contradictions.md, docs/progress.md
```

**Key contracts:** `EvidenceProposal`, `ExtractedClaim` (architecture §6.2); `OfficialEvidenceStore` (Pydantic mirror plus a jsonschema check against the vendored file); `Snapshot{snapshot_id, run_id, sha256, document}`; `DecisionProposal{disposition, route, assertions[{predicate, evidence_ids, clause_ids}], eligible_amount_eur: Decimal|None, reason_codes}`; `ValidationResult{ok, failures[{level, code, detail}]}`. Assertions use **typed predicates** (e.g. `INCIDENT_IN_POLICY_PERIOD`, `REPAIR_AMOUNT`, `DEDUCTIBLE`, `EXCLUDED_EVENT`) so the validator checks values, not words.

**Tests in M1:** CT-001, 002, 003, 004 (raw fixture dir made unreadable + import denial), 005, 006, 007, 008, 009, 010, 011, 012, 013, 019, 020, 021, 022, the 4 golden cases, a "fixtures unchanged" test and a "no `expected-results`/claim-ID in runtime code" grep test.

**Repro:** `make setup && make test && make demo`, which writes `results/CLM-SYN-00{1..4}.decision.json`, `results/example-decision.json` and the evidence snapshots.

**Definition of done:** all tests above actually run green, with logs captured in `results/m1-test-log.txt`. No module claims more than it does (no DB, API, auth, image extraction or eval set yet; these are listed as gaps in `docs/progress.md`).

**Next (M1b → M2):** SVG image extractor (B-11), which adds the third modality and the damage-zone and severity checks; then PostgreSQL, intake, jobs and the API (B-12..B-14).

## 7. Blockers and decisions needed from the team

| ID | Issue | Proposed handling |
|---|---|---|
| B-01 | Which repo/branch receives the submission (`Hackathon_src` `team-XX` vs a fork)? | Develop locally in `git init`; push only when you confirm. **I have not run `git init` yet** |
| B-02 | Reusing other teams' code | **Resolved:** owners granted permission (confirmed by the team lead). Copy with an attribution header and our own tests |
| B-03 | PyMuPDF and Ultralytics are AGPL-3.0 | Use pypdf and RF-DETR, or accept AGPL for the whole repo by ADR |
| B-04 | Python 3.10 locally vs 3.12 target | Write code compatible with 3.10+ and pin 3.12 in Docker/CI; install 3.12 locally when convenient |
| B-05 | Docker daemon not running | Needed from M2 (PostgreSQL). Start Docker Desktop before then |
| B-06 | Materiality interpretation (ADR-0002) for CLM-SYN-004 and the ambiguous image in CLM-SYN-002 | Team sign-off |
| B-07 | Real team names for owners A–E | Fill in `docs/progress.md` |
