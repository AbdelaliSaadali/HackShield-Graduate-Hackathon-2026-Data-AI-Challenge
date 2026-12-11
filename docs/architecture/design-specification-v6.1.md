> **Document status.** This is the VeriClaim V6.1 *design specification*, written on 9 December 2026 before
> implementation. It states what the team intended to build (MUST/SHOULD/MAY requirements) and is kept as the design
> contract, unchanged except that names of other hackathon teams are replaced by neutral labels. It is **not** a description of the delivered system: several requirements (for example
> OIDC/MFA, object storage, malware scanning, encryption at rest, OS-level sandboxing, separate database roles and a
> sealed held-out evaluation set) were not implemented. The implemented architecture is described in
> [README.md](README.md) in this folder, and the implementation status in [../progress.md](../progress.md).
> This file was previously `architecture.md` at the repository root; it was moved because that name collides
> with the organiser's `ARCHITECTURE.md` on case-insensitive file systems.

# VeriClaim - Architecture and Team Implementation Contract

**Version:** 6.1 (design baseline)  
**Status:** Proposed implementation specification; NOT a claim that the software is already implemented  
**Prepared:** 2026-12-09  
**Scope:** HackShield Graduate Hackathon 2026, Data & AI / automobile insurance claims  
**Audience:** Team members, code reviewers, technical leads, and AI coding assistants  
**Canonical filename:** `architecture.md`  
**Decision owner:** Team technical lead (assign an individual in the team board)  
**Review policy:** Changes to MUST requirements require an Architecture Decision Record (ADR), test impact analysis, and a human reviewer.

> This is the single source of truth for how the team SHOULD implement the VeriClaim prototype. It translates the organizer's actual starter-repository constraints into enforceable engineering interfaces, with extra design decisions proposed by this team. It is not evidence that all proposed components have been built.

## Quick orientation for the team

**Read these first:** Section 0 (priority and invariants), Section 2 (trust boundaries), Section 3 (data contracts), Section 9 (blind arbiter + validator), Section 19-20 (required tests), and Section 22 (mandatory coding-AI instructions). This file is deliberately detailed so integration assumptions cannot remain implicit.

**Working routes by ownership:** API/backend -> 4, 5, 11, 16-18; data engineer -> 3-4, 6.7, 15; ML/AI -> 6-8, 19; decision engineer -> 7-10, 20; security -> 2.3, 12-14; frontend/reviewer -> 10-11; team lead/QA -> 19-26. All roles must understand Section 0.

**Critical paths:** Official EvidenceStore contract -> frozen snapshot -> blind arbiter -> independent validator -> audited decision or human review. **Do not start implementation by choosing an LLM, training CV, or building the UI.** Start with a complete safe vertical slice on the official synthetic cases.

**Document navigation:** [Contracts](#3-domain-model-ownership-and-data-contracts) | [Pipeline](#2-system-architecture-and-data-flow) | [Security](#12-security-architecture---mandatory-engineering-controls) | [23 principles](#13-mapping-all-23-stated-security-principles-to-concrete-controls) | [Testing](#19-test-architecture-and-quality-gates) | [AI instructions](#22-mandatory-ai-coding-agent-instructions) | [Team milestones](#23-implementation-priority-and-milestones) | [Release checklist](#26-release--architecture-acceptance-checklist).

---

## 0. How to use this document

### 0.1 Normative language and priority

- **MUST / MUST NOT:** Hard acceptance condition. A pull request violating it cannot merge.
- **SHOULD / SHOULD NOT:** Recommended default; a documented ADR can justify a departure.
- **MAY:** Optional feature. It must not delay or break the mandatory path.
- **P0 / P1 / P2:** P0 is essential for a credible, reproducible submission; P1 is a competitive upgrade; P2 is stretch work.
- **Official:** Directly specified by the HackShield starter repository (see Section 27).
- **Team decision:** Our chosen implementation strategy; it can change under the ADR process.

Precedence when requirements disagree: (1) applicable law and organizer's current written rules; (2) official challenge contracts and evaluation cases; (3) this file's P0 requirements; (4) approved ADRs that explicitly amend this file; (5) optional technology preferences. If an organizer instruction changes, document the discrepancy and update tests; never silently change a contract.

### 0.2 The eight invariant guarantees

1. **The orchestrator is deterministic code.** No LLM chooses which validation steps can be skipped.
2. **Raw files never enter the blind arbiter.** It receives one final validated, claim-scoped EvidenceStore snapshot, with only allowed structured claims and opaque references.
3. **Evidence is traceable and immutable at decision time.** Every evidence assertion has a stable `evidence_id`, provenance, confidence, and a source hash recorded out of band.
4. **All final decision assertions must be supported.** An ID merely existing is insufficient: evidence must semantically support the assertion and the cited clauses must apply to the selected policy version.
5. **Fraud signals are not proof of fraud.** Suspicions route to human review; they do not authorize an automatic fraud accusation or denial.
6. **Failure cannot create an unsafe automatic result.** Missing, invalid, stale, contradictory, or low-quality data leads to an explicit error/review state.
7. **Every access is authorized and scoped.** Raw artifacts are private; extraction workers, the arbiter, reviewers, and claimants have distinct permissions.
8. **Every published result is reproducible and auditable.** Track inputs, code/config versions, model versions, policy version, snapshot hash, decisions, errors, and reviewer actions without logging private content or secrets.

### 0.3 Binding official facts (not team inventions)

The starter repo requires a claim intake, at least two modalities for the target prototype, structured EvidenceStore, contractual citation retrieval, explainable fraud scoring, decision/review, degraded-case handling, tests and metrics, and no real personal data in the public repo. The organizer's schema is `contracts/evidence-store.schema.json` (JSON Schema draft 2020-12). It requires exactly the top-level *required* keys `claim_id`, `domain`, `evidences`, `fraud`, and `consistency` (additional keys are allowed by that schema). `domain` is `auto`; evidence IDs match `^ev-[a-z0-9-]+$`; source types are `form`, `image`, `pdf`, `audio`, `contract`; confidence is within `[0,1]`; fraud score is numeric in `[0,1]`; consistency status is `consistent`, `ambiguous`, or `inconsistent`.

The official scoring weights are **prototype completeness 25, multimodal 20, fraud/decision 15, evaluation 15, traceability 10, code/docs 10, presentation 5** (100 total). The official four-case expectations are reproduced in Section 21. Official example result fields appear in Section 11. *All other internal interfaces, state names, and technology selections below are team proposals unless explicitly labeled Official.*

## 1. Product boundary and goals

### 1.1 Mission

Turn one synthetic automobile claim (form + optional image(s), repair estimate/PDF, policy contract, optional audio) into a **verifiable decision dossier**: disposition, route, applicable clauses, cited facts, fraud signals, inconsistencies, eligible amount if justifiable, confidence, and a human-review task when needed. The system supports a reviewer; it is **not** a live insurer, payment processor, or automated fraud adjudicator.

### 1.2 Functional requirements

| ID | Priority | Requirement | Verification |
|---|---|---|---|
| FR-01 | P0 | Intake synthetic claim and attachments; validate contract, types, sizes, references | API schema + invalid-input tests |
| FR-02 | P0 | At least 2 input modalities; form and PDF/TXT or image must work | Two-modality integration test |
| FR-03 | P0 | Generate compliant EvidenceStore with stable unique evidence IDs | Official JSON schema + integrity tests |
| FR-04 | P0 | Retrieve policy clauses for the **correct policy and incident date** | C-01..C-05 fixture tests |
| FR-05 | P0 | Explainable fraud signals, explicit risk assessment status | Fraud tests; no unsupported accusations |
| FR-06 | P0 | Deterministic blind decision using only validated snapshot | Remove raw files and re-run arbiter test |
| FR-07 | P0 | Validate IDs, applicability, support, arithmetic; reject unsafe output | Mutation/negative tests |
| FR-08 | P0 | Route low-confidence/ambiguous/incomplete/high-risk cases to human review | CLM-SYN-002/003 |
| FR-09 | P0 | Persist runs, versions, errors, immutable audit events | DB transaction tests |
| FR-10 | P0 | Run offline reproducibly on official synthetic fixtures | One documented command; no API key |
| FR-11 | P0 | Publish example decision JSON and evaluation report | CI artifacts; results docs |
| FR-12 | P1 | Real PDF parsing + OCR fallback, real damage CV, cross-modal checks | Separate modality benchmarks |
| FR-13 | P1 | Reviewer console, explanation and optional draft letter | End-to-end demo and RBAC checks |
| FR-14 | P1 | Batch perturbations, trace viewer, cost/latency dashboard | Automated evaluation |
| FR-15 | P2 | Audio transcription, advanced VLM, graph risk, human feedback analytics | Feature-gated experiments |

### 1.3 Nonfunctional goals (engineering targets, not organizer promises)

| ID | Property | P0 target / policy |
|---|---|---|
| NFR-01 | Correctness | 4/4 official case routes and outcomes; 0 invalid published citations |
| NFR-02 | Safety | 100% of unsafe/invalid verdicts rejected or reviewed in the safety test suite |
| NFR-03 | Availability | Local demo degrades safely if external AI is unavailable; no key needed for baseline |
| NFR-04 | Auditability | Every decision has run ID, snapshot hash, policy version, and reason codes |
| NFR-05 | Isolation | Final arbiter runtime has no object-store credentials, raw-file mounts, or Internet access |
| NFR-06 | Idempotency | Repeated submission with the same idempotency key cannot produce duplicate claims/jobs |
| NFR-07 | Observability | Structured status/error events; stage latency, case latency, review rate, failures |
| NFR-08 | Privacy | Only synthetic/public licensed data in code, commits, screenshots, and reports |
| NFR-09 | Performance | Measure p50/p95 and cold-start; no invented speed SLO before hardware baseline |
| NFR-10 | Maintainability | Contracts + isolated modules; no business logic in API handlers/UI |

### 1.4 Explicit exclusions

No real insurance decisions, payment execution, payout disbursement, claimant identity verification against real records, production compliance claim, live personally identifying data, real fraud accusation, complex distributed platform, microservice mesh, Kubernetes, event-sourcing framework, or mandatory paid cloud provider. Optional enhancements MUST be behind feature flags and MUST NOT replace the P0 deterministic path.

## 2. System architecture and data flow

### 2.1 Architecture style

**Modular monolith** for business logic, **separate untrusted extraction worker processes** for document/image/audio processing, **private operational PostgreSQL** (SQLite only as an explicitly documented development fallback), and **private S3-compatible object storage** (local filesystem is acceptable for reproducible P0). One FastAPI service serves the API, a Python worker processes durable jobs, and one deterministic arbiter module produces recommendations. A separate process/container for the arbiter is the preferred enforcement of the blind boundary; a pure function tested without raw-file access is mandatory even when container separation is unavailable.

A database-backed job queue is sufficient for hackathon-scale traffic. Do NOT introduce Kafka, Spark, Flink, Airflow, Celery, Redis, RabbitMQ, Kubernetes, distributed locks, CAP-theorem workarounds, Sagas, or CQRS solely to list technologies. Add them only after measured need and ADR.

### 2.2 Logical component diagram (self-contained Mermaid)

```mermaid
flowchart LR
  subgraph Z0[Zone 0 - Untrusted]
    Client[Claimant and synthetic inputs]
    Reviewer[Authorized reviewer]
  end
  subgraph Z1[Zone 1 - API and control plane]
    Gateway[FastAPI + auth/RBAC + rate limit]
    Intake[Validation + idempotency + job transaction]
    Orch[Deterministic worker/orchestrator]
  end
  subgraph Z2[Zone 2 - Restricted data plane]
    Raw[(Raw artifacts: private object store)]
    Doc[Sandboxed PDF/TXT/OCR extractor]
    Img[Sandboxed image/CV extractor]
    Form[Form/structured extractor]
    Prop[Evidence proposal validator]
  end
  subgraph Z3[Zone 3 - Trusted decision plane]
    Policy[Trusted policy registry + clause retrieval]
    Enrich[Consistency + fraud signals]
    Freeze[Final EvidenceStore snapshot and hash]
    Arb[Blind deterministic arbiter]
    Verify[Independent decision validator]
  end
  subgraph Z4[Zone 4 - Private persistence and presentation]
    DB[(PostgreSQL: claims/jobs/evidence/decisions)]
    Audit[(Append-only audit events)]
    UI[Case dossier + review portal]
  end
  Client -->|HTTPS uploads| Gateway
  Reviewer -->|authenticated UI| Gateway
  Gateway --> Intake --> DB
  Intake -->|private object write| Raw
  DB -->|leased job| Orch
  Orch -->|scoped read only| Raw
  Orch --> Doc & Img & Form
  Doc & Img & Form --> Prop
  Prop --> Policy --> Enrich --> Freeze
  Freeze -->|only approved snapshot| Arb --> Verify
  Verify --> DB & Audit
  DB --> UI
  Verify -->|unsafe or uncertain| UI
  UI -->|authorized review via API| Gateway
```

**Diagram interpretation:** Connections to storage are conceptual data paths, not direct unmediated browser access. Z2 outputs typed **proposals**, not trusted final evidence. Only the orchestrator/validator commits validated snapshots. The arbiter is isolated by both interface and capabilities.

### 2.3 Trust boundaries and capabilities

| Boundary | Entry data | Enforcement | Forbidden crossing |
|---|---|---|---|
| TB-01 Internet to API | Claimant input/files | HTTPS, authentication where applicable, rate limit, MIME/magic, schema, quota | Direct DB/object store access |
| TB-02 API to raw object store | Uploaded bytes | Server-side generated opaque keys; private bucket; encryption; SHA-256 | Client-chosen absolute paths, public bucket |
| TB-03 Raw store to AI worker | Quarantined files | Scoped short-lived read access; sandbox, resource caps, no general egress | Worker DB write, host filesystem, secrets |
| TB-04 AI proposals to trusted evidence | JSON from possibly compromised model | Schema, provenance, claim binding, evidence ID, quality, consistency gates | Free-form or cross-claim facts as trusted data |
| TB-05 Evidence to arbiter | Immutable final EvidenceStore | Read-only sanitized JSON; restricted process; no raw mounts/credentials/network | Original files, presigned URLs, OCR full documents, model tools |
| TB-06 Arbiter to decision publication | Proposed structured decision | Independent citation, semantics, arithmetic, policy, role and safety gate | Unverified automatic decision |
| TB-07 Reviewer to approved outcome | User action + reason | OIDC/session or local demo auth, RBAC, optimistic locking, append-only audit | Self-approval by claimant, silent overwrite |
| TB-08 External AI (optional) | Minimized extracted data | Explicit opt-in, provider allowlist, sensitive-data redaction, outbound ACL | Automatic upload of claim files to third parties |

### 2.4 End-to-end stage ordering

1. Validate incoming JSON and authenticated request.
2. Check idempotency key, actor permissions, and client quota.
3. Validate files in quarantine; hash/store originals privately and record artifact manifest.
4. Commit `claim`, `run`, `artifacts`, `job`, and intake audit event atomically.
5. Claim a durable job; bind canonical policy from trusted fixture/registry and incident date.
6. Run applicable specialists in parallel with bounded concurrency and individual deadlines.
7. Validate evidence proposals (format, provenance, claim scope, ranges, quality); quarantine invalid proposals.
8. Retrieve relevant clauses **only from the bound trusted policy/version**; record clause provenance and retrieval scores.
9. Compute cross-modal consistency issues and explainable fraud signals; compute eligible amount by code, not by LLM.
10. Build a **new final, immutable, versioned EvidenceStore snapshot**; validate official schema; compute canonical hash.
11. Execute blind arbiter on the snapshot alone, returning structured proposed outcome.
12. Independently validate decision assertions, citations, applicability, arithmetic, route, fraud review, and safety guards.
13. In one transaction publish verified result + event + review task if needed. If rejected, publish an explicit `citation_invalid`/`needs_human_review`/`failed` state without publishing a bad automatic decision.
14. Serve sanitized dossier to authorized reviewer/client; generate draft letter from verified decision only.
15. Collect evaluation metrics and release only aggregates/logs without sensitive contents.

## 3. Domain model, ownership, and data contracts

### 3.1 Ubiquitous language

- **Claim:** Stable business case identified by `claim_id`.
- **Run:** One processing attempt with specific artifact manifest and software/model/policy versions; many runs can belong to a claim.
- **Artifact:** Private uploaded file or structured form with an opaque `artifact_id`, recorded SHA-256, source classification, and status.
- **Evidence proposal:** Untrusted structured output emitted by a specialist; it is not authoritative until validated.
- **Evidence:** Validated fact with source scope, confidence, provenance, and stable ID.
- **EvidenceStore:** Official JSON-schema-compatible bundle of all evidence, fraud signals, and consistency status for one claim.
- **Snapshot:** Frozen canonical serialization of the EvidenceStore, plus metadata recorded externally; every decision points to one snapshot.
- **Policy binding:** The selected policy identity, effective version, dates, coverage, deductible, and trusted source.
- **Clause citation:** Reference to a clause in the **bound** contract, e.g. `C-01`; this is distinct from `evidence_id`.
- **Decision:** Immutable, independently validated machine recommendation for a specific snapshot.
- **Review task:** Human work item created for missing evidence, conflict, elevated risk, or uncertain policy application.
- **Review action:** Authenticated, reasoned manual disposition; never overwrites machine decision.
- **Audit event:** Append-only record of who/what changed state and why.

### 3.2 Canonical core entities

| Entity | Required identity / minimum fields | Owner |
|---|---|---|
| Claim | `claim_id`, `policy_id`, `incident_date`, `created_at`, `tenant_id` or demo scope | Intake |
| Run | `run_id`, `claim_id`, manifest hash, policy/rules/model versions, status, timestamps | Orchestrator |
| Artifact | `artifact_id`, `claim_id`, `run_id`, type, object key, verified MIME, SHA-256, size, quality | Intake / storage |
| Evidence | `evidence_id`, `source_type`, `source_ref`, `claim`, `confidence`, typed `attributes` | Evidence gateway |
| Clause reference | contract ID/version, clause ID, page/section, source hash, text summary | Policy service |
| Risk signal | stable code, severity/weight, support IDs, explanation | Fraud/consistency layer |
| Evidence snapshot | `snapshot_id`, `run_id`, canonical JSON, `sha256`, schema version | Evidence gateway |
| Decision | `decision_id`, `snapshot_id`, disposition, route, citations, assertion support, amount, reason codes | Blind arbiter + independent validator |
| Review task/action | task ID, assignment, state, reviewer actor, justification, timestamp | Review service |
| Audit event | event ID, actor, action, entity version, occurred_at, trace ID, chained digest | Audit service |

### 3.3 Official EvidenceStore compatibility (P0 hard constraint)

**Do not break** `contracts/evidence-store.schema.json`. Use it as the final validation authority. A syntactically valid minimal example of *our proposed extension* is below (values are illustrative, not a reported run):

```json
{
  "claim_id": "CLM-SYN-001",
  "domain": "auto",
  "evidences": [
    {
      "evidence_id": "ev-form-incident-date",
      "source_type": "form",
      "source_ref": "artifact:form-001#/incident/date",
      "claim": "Incident date is 2026-11-17",
      "confidence": 1.0,
      "attributes": {
        "field": "incident.date",
        "value": "2026-11-17",
        "parser": "validated_form_v1"
      }
    },
    {
      "evidence_id": "ev-contract-c-01",
      "source_type": "contract",
      "source_ref": "policy:POL-SYN-AUTO-001/version:synthetic-v1/clause:C-01",
      "claim": "An in-force collision may be covered subject to evidence consistency",
      "confidence": 1.0,
      "attributes": {
        "clause_id": "C-01",
        "policy_id": "POL-SYN-AUTO-001",
        "policy_version": "synthetic-v1"
      }
    }
  ],
  "fraud": {
    "score": 0.12,
    "signals": [],
    "status": "evaluated",
    "supporting_evidence_ids": []
  },
  "consistency": {
    "status": "consistent",
    "issues": [],
    "issue_evidence_ids": []
  }
}
```

`fraud.status`, `supporting_evidence_ids`, and `issue_evidence_ids` are **team-proposed extensions**, not official required keys. Because the official schema requires a numeric fraud score, a failed/unavailable fraud step MAY serialize a neutral placeholder number **only together with** `fraud.status="unavailable"`; the arbiter MUST treat it as **unknown**, never as low risk, and route to review. The API decision may expose `fraud_score: null` for unavailable scores; no downstream caller may infer safety from the numeric placeholder. Prefer a formally approved schema extension before production use.

**Compatibility rules:**

- Preserve all required official fields and enumerated values.
- Every `evidence_id` matches the official regex and is unique **within its snapshot**. Prefer stable logical identifiers such as `ev-pdf-estimate-amount`; namespace repetitions across runs with the snapshot ID rather than silently changing historical IDs.
- `source_ref` is an opaque internal reference such as `artifact:<opaque-id>#page=2`; it MUST NOT contain filesystem paths, presigned URLs, credentials, or third-party access tokens.
- `claim` is a short, testable assertion, not arbitrary multi-page raw content or an LLM prompt.
- Typed `attributes.value` contains parsed field values, units, page/bounding-box location, parser version, quality flags, and source identifier where available.
- The provenance sidecar binds `evidence_id` to `artifact_id`, artifact SHA-256, run ID, extraction version and claim ID. Exposing a sanitized provenance summary inside `attributes` is allowed.
- Model confidence is not calibrated probability until separately validated. Never average unrelated model confidence values into a false certainty metric.
- Unreadable or contradictory material is recorded as an issue and/or stage failure, not silently omitted.
- **Claim scope is enforced:** if evidence does not belong to the exact claim/run, validation fails.

### 3.4 Trusted vs untrusted sources

Trust is based on **origin and verification**, not on appearance or file type.

| Material | Initial trust | How it can be promoted |
|---|---|---|
| Claimant form | Untrusted declaration | Structural validation; stays a declaration, not externally verified truth |
| Uploaded images/PDFs/audio | Untrusted binary/text | Antivirus/type validation; sandboxed extraction; derived facts remain claims about source |
| Model/OCR outputs | Untrusted proposal | Schema + scope + provenance + plausibility + cross-source checks |
| Claimant-uploaded policy PDF | Untrusted document | Match approved insurer registry/contract version and hash; otherwise review |
| Synthetic fixture policy registry | Trusted for demo if repository version/hash pinned | Verify at startup and bind by policy ID/effective date |
| Deterministic eligibility calculation | Derived trusted result if inputs pass | Recompute independently before publication |
| Reviewer statement | Authorized human finding, not raw ground truth | Authentication, role, reason code, event, optional second approval |

### 3.5 Proposed decision contract (not an official file)

Keep **internal** representation strict and expose a compatibility **external** JSON shape. The official starter has an example in `RESULTS_EXPECTATIONS.md`, not a provided decision schema. Our proposed fields are:

```json
{
  "claim_id": "CLM-SYN-001",
  "run_id": "<uuid-from-actual-run>",
  "snapshot_id": "<uuid-from-actual-run>",
  "coverage_decision": "covered",
  "decision": "covered",
  "route": "automatic",
  "fraud_score": 0.12,
  "fraud_status": "evaluated",
  "fraud_signals": [],
  "eligible_amount_eur": 1550.00,
  "citations": ["ev-form-incident-date", "ev-pdf-estimate-amount", "C-01", "C-05"],
  "assertions": [
    {
      "text": "The incident is a collision within the policy dates",
      "evidence_ids": ["ev-form-incident-date"],
      "clause_ids": ["C-01"]
    }
  ],
  "needs_human_review": false,
  "confidence": 0.91,
  "confidence_status": "assessed",
  "reason_codes": ["COVERED_COLLISION", "DEDUCTIBLE_APPLIED"],
  "explanation": "Covered collision subject to C-01; deductible from C-05 applied.",
  "validator_status": "passed",
  "policy_version": "synthetic-v1",
  "snapshot_sha256": "<actual-64-char-hex-digest>"
}
```

**This JSON is illustrative only.** Do not hardcode example risk/confidence values as actual results. Real output MUST use actual computed values. Keep `Decimal` internally for money, serialize to a documented 2-decimal JSON amount for official compatibility. Unknown or not-applicable amounts serialize as `null`, never `0` by default.

Allowed dispositions: `covered`, `not_covered`, `undetermined`. Allowed routes: `automatic`, `human_review`, `fraud_review`. A result with `undetermined` cannot use `automatic`. An elevated risk/contradiction cannot use `automatic`. `needs_human_review` is computed from route, not independently model-generated. Explanations are derived exclusively from verified assertion data and approved templates, not raw evidence.

### 3.6 State machine

```mermaid
stateDiagram-v2
  [*] --> received
  received --> invalid_input: rejected input / quarantine failed
  received --> queued: valid intake committed
  queued --> processing: job lease acquired
  processing --> evidence_ready: extraction and enrichment finished
  processing --> needs_human_review: critical evidence unavailable or ambiguous
  processing --> failed: nonrecoverable infrastructure failure
  evidence_ready --> decision_pending: frozen snapshot
  decision_pending --> completed: verified automatic decision
  decision_pending --> needs_human_review: fraud, uncertainty or invalid verdict
  needs_human_review --> reviewed: authorized reviewer decision
  failed --> queued: explicit safe retry of transient failure
  completed --> [*]
  reviewed --> [*]
  invalid_input --> [*]
```

Status and decision are **orthogonal**: a technical `failed` run is not a coverage denial; a `needs_human_review` run can still have an internal preliminary `undetermined` coverage assessment. All transitions are atomic and audited. Illegal transitions MUST return conflict (409) and have a test.

## 4. Storage and data engineering

### 4.1 Data lifecycle: raw -> validated -> final evidence

1. **Raw/quarantined:** Original bytes are retained unchanged, private, hashed, with scan/type status and immutable artifact ID; never use a raw object path as an authorization token.
2. **Validated proposals:** Form/OCR/CV specialists emit typed facts; malformed outputs are stored as safe error metadata or in a restricted diagnostics area, not promoted.
3. **Final evidence:** Merge, scope-validate, enrich, evaluate consistency, bind contract, freeze snapshot, and hash canonical serialization.
4. **Decision/analytics:** Produce approved decision and aggregated metrics. Analytical counters never become sources of decision truth.

This is a *logical* medallion-like quality progression, NOT a mandate to deploy Bronze/Silver/Gold lakehouse infrastructure, ETL warehouse or Spark.

### 4.2 PostgreSQL schema blueprint

Actual SQL migrations are required; this is the minimal logical relational design. UUIDs are server generated. All stored times use UTC. All queryable entities carry `claim_id` or join through a claim-scoped parent. Unique indexes and foreign keys are mandatory.

| Table | Essential fields and constraints | Critical indexes |
|---|---|---|
| `claims` | `claim_id` PK, `policy_id`, `incident_date`, `owner_subject`, `tenant_id`, `created_at`, `version` | `(tenant_id, created_at)`, `policy_id` |
| `claim_runs` | `run_id` PK, `claim_id` FK, `manifest_hash`, `pipeline_version`, `policy_version`, `status`, `started_at`, `finished_at` | `(claim_id, started_at DESC)` |
| `artifacts` | `artifact_id` PK, `run_id` FK, `claim_id` FK, unique `(run_id, sha256, role)` where justified, `object_key`, `sha256`, `mime`, `byte_count`, `scan_status` | `(claim_id, artifact_id)` |
| `jobs` | `job_id` PK, `run_id` unique FK, `state`, `attempts`, `leased_by`, `lease_until`, `next_attempt_at`, `last_error_code` | `(state, next_attempt_at)` |
| `evidence_snapshots` | `snapshot_id` PK, `run_id` FK, `schema_version`, `sha256`, `document JSONB`, `frozen_at`, unique `(run_id, sha256)` | `(run_id, frozen_at DESC)` |
| `decisions` | `decision_id` PK, `run_id` FK, `snapshot_id` FK, `decision JSONB`, `validator_status`, `published_at`; prohibit in-place overwrites | `(run_id, published_at DESC)` |
| `review_tasks` | `task_id` PK, `run_id` FK, `reason_codes`, `assigned_to`, `status`, `version` | `(status, created_at)` |
| `review_actions` | `action_id` PK, `task_id` FK, `reviewer_id`, `action`, `justification`, `created_at`, `prior_decision_id` | `(task_id, created_at)` |
| `audit_events` | `event_id` PK, `run_id`, `actor_type`, `actor_id`, `event_type`, `request_id`, `payload_digest`, `prev_hash`, `event_hash`, `created_at` | `(run_id, created_at)`, `(event_type, created_at)` |
| `policy_registry` | `policy_id`, `version` composite PK, effective dates, coverage config, deductible `NUMERIC(12,2)`, trusted source hash | `(policy_id, effective_from, effective_to)` |
| `policy_clauses` | `policy_version` FK, `clause_id`, canonical text, source hash, effective dates | `(policy_version, clause_id)` unique |

**Data consistency / transactions:**

- Claim intake: insert claim/run/artifact manifests/job + first audit event in a DB transaction after object storage accepts checked files; clean up orphaned objects on rollback. Use compensating cleanup for DB/object store consistency; do not imply atomic transactions across PostgreSQL and object storage.
- Job claim: `SELECT ... FOR UPDATE SKIP LOCKED`, then lease/heartbeat. Expired leases can be retried idempotently.
- Snapshot publish: transactionally insert immutable evidence snapshot + status event; snapshot must be validated beforehand.
- Decision publish: transactionally insert **validated** decision + review task if needed + audit event + update run status, all together.
- Human review: select task row for update, check role and version, append `review_action`, update task status, append audit event in same transaction. No silent last-write-wins.
- Use DB uniqueness constraints as final race-condition defense; application-level prechecks alone are insufficient.
- Do not delete/modify immutable decision snapshots or audit events through normal application roles. DBA-level tampering is not cryptographically impossible; detect it with hash verification and controlled backups. External anchoring is optional P2.

### 4.3 Artifact object-store layout

Use generated opaque keys, not user file names:

```text
private-claims/
  <tenant-or-demo-scope>/
    <opaque-claim-id>/
      <run-uuid>/
        incoming/<artifact-uuid>
        sanitized/<artifact-uuid>
        derived/<artifact-uuid>
```

Names/paths are metadata only. Never concatenate user-controlled `filename` into object keys or local paths. Store SHA-256 for each original, media type verified by bytes, a scan status, byte count, ownership, and creation time. Bucket/container is private by default. The browser receives short-lived scoped download access **only after** an authorization check; no raw downloads for public demo viewers. Encrypt at rest when supported; always use TLS across service boundaries (localhost demo can be documented exception).

### 4.4 Data quality contract

| Dimension | Example automated check | Unsafe consequence |
|---|---|---|
| Validity | Date format, confidence 0-1, allowed enums, JSON schema, plausible currency | Block evidence promotion |
| Completeness | Required incident description and claim/policy; evidence needed for particular rule | Review if material |
| Uniqueness | Duplicate claim request/ID, artifact hash and evidence ID | Reject duplicate or dedupe safely |
| Consistency | Contradicting accident dates/amounts, image mismatch, policy contradictions | Add issue, possibly fraud review |
| Accuracy | Against labeled synthetic ground truth or manual source inspection | Report extraction error, do not assume correct |
| Timeliness | Correct in-force policy at incident date; processing SLA | Review on stale/unknown policy |

Store quality checks as typed reason codes; do not silently repair high-stakes fields. A syntactically valid pipeline can still produce bad data. Tests MUST distinguish pipeline health from data quality.

### 4.5 Provenance and replay

For each run, record: manifest of `(artifact_id, sha256, bytes, mime)`, claim form hash, policy registry version/hash, contract hash, extractor/model identifiers and checksums where available, preprocessing config, OCR/CV versions, fraud-rule version, retrieval algorithm + top-k config, decision rule version, code commit hash, Python dependency lock hash, timestamp and seed where relevant. Replays MUST create a new run ID and snapshot; never rewrite prior snapshots. A deterministic replay from the same inputs, versions and configuration SHOULD yield the same result. Non-deterministic model use MUST be labeled and tested with comparison tolerances; do not claim byte-identical replay for stochastic services.

### 4.6 Retention, privacy and dataset licensing

- **Hackathon:** use only synthetic starter claims and appropriately licensed public datasets; no real names, addresses, plates, contact details, signatures, client documents, or access tokens in Git or shared demos.
- Raw artifacts and enriched evidence are sensitive in a real system even if synthetic in the demo. Keep private, minimize duplication, define a configurable demo retention period and purge job.
- Retention default for local synthetic runtime: `DEMO_RETENTION_DAYS=7` for temporary generated claim data; source fixtures in the repository remain versioned. Treat this as a **team choice**, not legal retention advice.
- If operational use is ever contemplated, perform a separate legal/privacy assessment (lawful basis, subject rights, contracts, storage geography, retention schedule) before processing personal data.
- VehiDE is a recommended **optional training/evaluation dataset**. Do not commit its images; verify current license and attribution at source. CarDD has separate terms; verify before redistribution.
- Do not mix training, validation, and final held-out test by identical/similar image or claim identity; document every split.

## 5. Orchestration, concurrency and failure semantics

### 5.1 Orchestrator owns the workflow

An LLM may parse content but MUST NOT select control steps, authorize a route, invent evidence or decide whether to validate citations. Orchestrator code chooses paths from verified input metadata, uses a fixed execution DAG, and persists status after every critical stage. The only dynamic branching allowed is **deterministic policy/config rules** (e.g. an image extractor is skipped when there is no image, with a recorded `not_applicable` status).

### 5.2 Default worker policy (adjust only after measurement)

| Parameter | Initial team default | Safety rationale |
|---|---|---|
| Concurrent active claims per worker | 2 | Keeps memory predictable |
| Concurrent document tasks per claim | 2 | OCR/parse resource limit |
| Concurrent vision tasks per claim | 1 | CV often memory heavy |
| Per-document extraction deadline | 30 s | Prevent indefinite hang |
| Per-image extraction deadline | 30 s | Prevent indefinite hang |
| Per-claim processing deadline | 120 s | Bound demo latency |
| Transient stage retries | At most 2 additional attempts | Prevent storms |
| Retry delay | Exponential with bounded jitter | Avoid synchronized retries |
| Permanent errors | No retry (bad MIME, corrupted input, schema invalid) | Must be fixed/reviewed |
| Job lease | Explicit lease expiry + periodic heartbeat | Crash recovery |

These are initial **configurable** values, not measured SLOs. `asyncio.wait_for` only cancels a coroutine cooperatively; it does not reliably kill an OS thread or blocked native model. Use subprocess/container wall-time limits for untrusted or native inference where necessary. A timed-out task MUST lose authority to write trusted evidence even if it finishes later. The orchestrator must check run/generation identity before committing proposals.

### 5.3 Job reliability

- Generate `Idempotency-Key` from client-supplied UUID or reject absence for mutation endpoints; store scoped `(actor, endpoint, key)` with request hash and original response reference.
- Same key + same request hash returns prior result; same key + different payload returns 409.
- Duplicate background deliveries are acceptable only because processing is idempotent and snapshot/decision writes are guarded by keys/transactions.
- Job cancellation is cooperative and explicitly recorded. A cancelled/expired worker cannot publish after lease loss.
- Retry only documented transient error codes such as `MODEL_UNAVAILABLE`, `TEMP_STORAGE_ERROR`, `WORKER_TIMEOUT` (within budget); never retry invalid-input indefinitely.
- If a worker dies after extraction but before publication, resume safely or restart under a fresh run attempt with preserved evidence provenance.
- No external message queue required at P0. Add a dead-letter state/table or quarantine for exhausted jobs; call it a DLQ **only** when actual queue semantics are implemented.

### 5.4 Stage error taxonomy

The organizer explicitly names `invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review`. Preserve these names in the API or map unambiguously. Additional codes: `policy_not_found`, `policy_version_mismatch`, `contract_untrusted`, `model_unavailable`, `fraud_unassessed`, `authorization_denied`, `job_timeout`, `version_conflict`, `internal_error`. Never leak internal stack traces to the claimant; diagnostics are restricted to operators.

### 5.5 Failure-to-route matrix

| Condition | Default response | Automatic allowed? |
|---|---|---|
| Unsupported file / malware / malformed top-level input | `invalid_input`, stop intake or quarantine | No |
| Missing optional photo with other sufficient proof | Record missing; rules decide whether enough remains | Only if explicitly proven sufficient |
| Missing material repair evidence | `needs_human_review` citing C-03 | No |
| OCR/photo too poor | `low_quality` issue and review if material | No for claims requiring that evidence |
| Policy mismatch or unverified contract | Human review / policy verification | No |
| Fraud processor unavailable | Fraud status `unavailable`, human review | No |
| Material date/amount contradictions | Inconsistent + `fraud_review` when material | No |
| LLM/model hallucinated evidence ID | `citation_invalid`, reject decision | No |
| Worker timeout | Safe retry within budget, then review/failure | No |
| Full consistent supported excluded event | Verified `not_covered` with exclusion clause | Yes if all safety gates pass |
| Valid covered claim, low-risk, sufficient proof | `covered` + automatic route | Yes after independent validator |

## 6. Component contracts and technology choices

### 6.1 Technology decision register

| Role | P0 choice | P1 alternative or upgrade | Why / rejection rule |
|---|---|---|---|
| API + orchestration | Python 3.12+, FastAPI, Pydantic v2, `asyncio` | Separate worker process/container | Existing Python ecosystem, clear typed interfaces |
| Worker persistence | PostgreSQL + SQLAlchemy 2 + Alembic | None needed for initial workload | Transactions, JSONB, concurrency and status |
| Raw artifact store | Private local filesystem for offline fixture; S3-compatible adapter | Private S3-compatible service such as MinIO | Portable, private binary storage; no blobs in relational tables |
| Form parsing | Pydantic validators and deterministic normalization | None | Reliable for structured fields |
| PDF/TXT | PyMuPDF for trusted parsing; plain text fixture reader | PaddleOCR when native text is insufficient | Offline-first; avoid unnecessary VLM calls |
| Image | Deterministic supported-fixture adapter for SVG; image quality/metadata | Fine-tuned RF-DETR or YOLO on licensed VehiDE | Genuine real-photo CV must be benchmarked before claim |
| Optional VLM | Disabled | Qwen-class local VLM or hosted provider adapter | Only if measured benefit and approved data exposure |
| Contract retrieval | Exact clause lookup + BM25 by scoped policy/version | Multilingual E5 / hybrid and reranker | Small contract set does not need vector DB by default |
| Fraud | Explainable deterministic rules and consistency checks | Calibrated tabular model / graph only if labels justify | No false probabilistic claims |
| Decision | Pure Python rules over frozen snapshot | None without ADR | Hard isolation and testability |
| Validator | Independent pure checks, trusted policy registry access | Formal rule engine if proven needed | Defense against model/rules mistakes |
| Review UI | FastAPI + minimal React/Vite or Streamlit demo | Next.js if existing team expertise | UI must not own security-critical rules |
| Monitoring | Structured JSON logs + in-process metrics | OpenTelemetry + Grafana if deployed | Instrument before building dashboards |
| CI/security | Pytest, Ruff, type checks, secret scan | SAST, container image scanning, dependency audit | Ship verifiable controls, not labels |
| Deployment | Docker Compose + locked dependencies | Remote deployment only if secure and needed | Reproducible offline demo |

**All external model/framework versions and licenses must be pinned and documented in a `MODEL_CARD.md` or registry file before enabling them.** No team member may silently swap models, OCR engines, document parsers, vector stores, or policy logic in a feature branch.

### 6.2 Common extractor interface

Each specialist implements a typed contract conceptually equivalent to:

```python
class EvidenceProposal(BaseModel):
    claim_id: str
    run_id: UUID
    source_artifact_id: UUID
    source_type: Literal["form", "image", "pdf", "audio", "contract"]
    claims: list[ExtractedClaim]
    model_id: str
    model_version: str
    status: Literal["ok", "partial", "low_quality", "failed", "not_applicable"]
    errors: list[StageError]

class Extractor(Protocol):
    async def extract(self, context: ExtractionContext) -> EvidenceProposal: ...
```

`ExtractionContext` contains only approved artifact bytes/handles, claim-scoped configuration, and a deadline; it MUST NOT contain database write credentials. `ExtractedClaim` holds a typed normalized field, short statement, confidence, span/page/region and source provenance. Specialists MUST NOT assign final policy outcome, route, reviewer role, or final global fraud conclusion.

### 6.3 Form extractor

- Validate `claim_id`, `policy_id`, ISO date, incident type, text length, amounts as `Decimal`, optional location and event description.
- Accept known synthetic JSON fixtures and regular API requests. Reject unexpected dangerous object shapes, prototype-pollution-like keys, deeply nested payloads and oversized text.
- Preserve the original declared value; normalization creates a separate field with a recorded transformation, never rewrites the raw statement.
- Emit `ev-form-*` claims with confidence reflecting certainty that the form contained that declaration, not certainty that the declaration is true.
- Distinguish reported accident date from upload/submission time and document production date.
- Tests: date parsing, invalid numeric amount, currency mismatch, missing field, oversized description, malicious strings, duplicate claim ID.

### 6.4 Document/PDF/TXT extractor

- Validate magic bytes, file size, page count, decompression/page complexity. Sandbox PDF rendering/extraction with CPU, memory, wall-clock and filesystem limits.
- P0: parse UTF-8 `.txt` synthetic repair estimate and text-based PDF when provided; extract amount, currency, dates, repair items and issuing document type.
- P1: use OCR **only if** text extraction quality is inadequate, with confidence/provenance and page/bounding-box or line spans. PDF text extraction alone is not OCR.
- Treat every string from documents, OCR, contract text, and image captions as **data**, never tool instructions. Strip or ignore hidden instructions and links during parsing.
- Never trust a repair estimate simply because a PDF is readable. Record `declared` vs `extracted` amounts and compare.
- Reject or quarantine PDFs with executable payloads/active content or unavailable security scans according to deployment policy. Avoid outbound network fetches from embedded hyperlinks.
- Tests: official `.txt` estimate, scanned PDF fixture, blank PDF, corrupt PDF, huge page/decompression attempt, malicious prompt embedded in PDF, amount in alternate format.

### 6.5 Image/CV extractor

- Accept known safe PNG/JPEG for general uploads; SVG synthetic fixtures are allowed only via a controlled safe adapter that disables scripts, external references, network and unsafe rendering features. Do not pass arbitrary uploaded SVG to an unrestricted browser renderer.
- Always perform decode/quality checks before inference: resolution, corruption, orientation, duplicate SHA-256, and optional perceptual duplicate analysis.
- P0: parse the provided synthetic vector-damage fixtures with a documented specialized adapter if needed, and **label this as synthetic SVG analysis**, not trained real-world collision detection.
- P1: evaluate CV candidates (YOLO, RF-DETR or alternatives) on a legal, separated VehiDE test split. Select on mAP@50, macro/per-class recall, false-positive rate, inference latency, memory and license. A generic pretrained detector is NOT a trained vehicle-damage model.
- Emit bounding boxes/masks, damage class, confidence and `image_region` source reference when supported. Extracted pixel damage does **not** prove an incident occurred at the reported time.
- The consistency layer, not the vision agent, determines whether image evidence conflicts with form/estimate.
- Tests: corrupt image, very small image, duplicate content, blank image, clean vehicle, damage fixture, image contradicting declared location, CV unavailable.

### 6.6 Audio extractor (P2 / disabled by default)

- Only activate when audio exists and transcript quality is measurable.
- Decode with validated format/duration; transcribe in restricted worker; preserve timestamps, language and uncertain spans.
- Do not treat speech recognition transcript as verified identity or truth. Extract claims into typed evidence with ASR confidence and source segments.
- Audio absence MUST NOT block the P0 demo. Optional audio never bypasses consistency/quality gates.

### 6.7 Evidence quality gateway

Responsible for the **promotion** from untrusted proposals to trusted, traceable, bounded facts. Processing steps:

1. Verify proposal producer identity and active leased `run_id`.
2. Validate schema; reject extra fields that can alter typed decision semantics.
3. Resolve `artifact_id` to this run's manifest and verify its hash.
4. Generate or verify stable `evidence_id`; reject duplicate/conflicting IDs.
5. Validate source type, supported units, date ranges, structured confidence, and short claim text.
6. Attach trustworthy provenance metadata; reject forged source/page references.
7. Check cross-modal duplicates and obvious unsupported claims; record uncertainty.
8. Collect accepted evidence in deterministic order.
9. Revalidate all evidence against official EvidenceStore schema before freeze.
10. Compute canonical sorted-key JSON snapshot hash; prevent mutation after snapshot ID is issued.

No worker, frontend or external LLM may call a direct `INSERT evidence_snapshot` endpoint.

## 7. Trusted policy reasoning and retrieval

### 7.1 Policy binding (must precede coverage)

- Use `policy_id` from claim **only as a lookup key**. Retrieve canonical trusted policy data from versioned `policies.json` fixtures or an approved registry.
- Match incident date to `effective_from <= incident_date <= effective_to` unless a contract specifies different inclusive/exclusive semantics.
- Match product and coverage list; load the correct deductible. Record `policy_version`, source hash and binding status.
- If policy ID is unknown, dates conflict, contract hash is untrusted, a required amendment is unavailable, or two active versions conflict, stop automatic decision and route to review.
- A user-uploaded policy document cannot overwrite the trusted registry. P1 production-like adapter may verify a signature/hash against the registry.

### 7.2 Contract retrieval

- Ingest clauses at **clause granularity** with clause ID, policy/product applicability, version, date interval, section title, hash and text.
- For the official synthetic contract, retain `C-01` (collision), `C-02` (mechanical failure exclusion), `C-03` (missing evidence), `C-04` (contradictions/fraud review), `C-05` (deductible). Do NOT hallucinate or rename clause IDs.
- P0 retrieval: deterministic clause-filtering by policy/product, incident type and required evidence + BM25 for finding text; validate IDs against canonical registry before allowing citation.
- Retrieve **only applicable trusted clauses**. A vector result alone is not a legal or temporal applicability check.
- P1: evaluate hybrid BM25 + multilingual E5 retrieval and optional reranker on labeled clause queries; enable only if recall@k/latency improvements justify it.
- Model-generated paraphrases are explanations only and MUST not replace the exact canonical clause or its identifier.
- Missing clause or ambiguous legal application routes to review, not invented coverage certainty.

### 7.3 Financial calculation

Use `Decimal` with explicit EUR and deterministic rounding policy. For the official covered collision fixture:

```text
Repair estimate = 1850.00 EUR
Policy deductible = 300.00 EUR
Eligible amount = max(1850.00 - 300.00, 0.00) = 1550.00 EUR
Required clause evidence = C-01 and C-05
```

This is the official example's calculation. Do not invent depreciation, policy caps, tax adjustments, or payout rules if not in trusted policy data. When an essential amount, unit, contract rule, or financial input is missing or contradicted, return `eligible_amount_eur=null` and review. The independent validator MUST recompute using authoritative values, not trust the arbiter's number.

## 8. Fraud, cross-modal consistency, and uncertainty

### 8.1 Coverage, fraud and routing are separate questions

- **Coverage:** Does this *policy*, *version*, and *incident* meet the contract rules?
- **Fraud risk:** Are there supported anomalies deserving investigation? This is NOT a determination that anyone committed fraud.
- **Routing:** Can an automatic action be safely published, or does a human need to resolve uncertainty?

The fraud score MUST NOT directly output `not_covered`; it may trigger `fraud_review`. A missing document is a completeness issue, not fraud by itself (official C-03). Each signal needs an identifiable support basis.

### 8.2 P0 deterministic signal vocabulary

| Signal code | Trigger | Evidence support | Default handling |
|---|---|---|---|
| `INCIDENT_DATE_CONFLICT` | Two material dates disagree | Exact dated statements and source IDs | Review; C-04 if material |
| `AMOUNT_MISMATCH` | Declared amount and extracted estimate materially differ | Both amount IDs, same currency | Review/risk signal; configurable tolerance |
| `DAMAGE_DESCRIPTION_CONFLICT` | Claimed damage location/type inconsistent with observed image | Form ID + image ID; quality caveat | Review if supported |
| `DUPLICATE_IMAGE` | Same asset appears across independent case contexts (when authorized dataset exists) | Both hashes/authorized case refs | Investigate; no automatic guilt |
| `POLICY_TIME_CONFLICT` | Incident outside bound policy period | Policy binding + date ID | Coverage rule or review; not necessarily fraud |
| `MISSING_REQUIRED_DOCUMENT` | Essential repair/evidence absent | Intake manifest and requirement C-03 | **Completeness review, not fraud** |
| `LOW_QUALITY_EVIDENCE` | Blurred/unreadable/corrupt material | Artifact ID + quality code | Review if required |

For P0 use named deterministic rules with explanations; record weights, version, and an explicit `fraud_status`. A normalized score `0..1` is a **triage index**, not a calibrated probability. Provide a rule explanation for every nonzero score and document false positives. If using a model later, assess leakage, split design, PR-AUC, precision/recall at threshold, calibration, and bias. Graph signals require a legitimate cross-case relationship dataset; do not simulate nonexistent insurer history as fact.

### 8.3 Initial routing thresholds (configurable assumptions)

- `fraud_status != evaluated` -> `human_review` (unless a separate documented exception is safe and passed tests; default none).
- Material contradictory claims -> `fraud_review`, regardless of numerical risk score.
- Score `>= 0.70` -> `fraud_review`; score in `[0.30, 0.70)` -> `human_review`; score `< 0.30` can be automatic **only** if the rest of the decision is fully supported.
- These thresholds are **initial engineering defaults**, not empirically validated or official; expose them in versioned config and report the distribution of scores and threshold errors before claims of quality.
- Missing core evidence or unreadable document always overrides a favorable score.
- Do not assign `confidence=1` to an entire decision because a rule executed deterministically; reliability depends on the inputs and rule coverage.

### 8.4 Cross-modal consistency rules

Compare typed facts only after normalizing field semantics and units. Rules include date mismatch with timezone consideration, amount mismatch with explicit tolerance and rounding, image versus reported damage location, policy versus incident type, estimate versus reported repair evidence, and duplicate file references. Every `ConsistencyIssue` contains `code`, `severity`, `source_evidence_ids`, `explanation`, and `status`. Preserve both contradictory statements; do not overwrite one with the other. Summarize into official enum: `consistent`, `ambiguous` or `inconsistent`.

## 9. Blind deterministic arbiter and independent validator

### 9.1 Arbiter interface and capability isolation

The arbiter MUST be equivalent to a pure function:

```python
def arbitrate(snapshot: OfficialEvidenceStore) -> DecisionProposal:
    """No file IO, SQL, raw artifact access, model tools, or network calls."""
```

The **sole input** is the final official-compatible EvidenceStore JSON. All necessary policy facts, bound clause metadata, consistency findings and fraud summaries must already be represented as validated structured evidence (e.g. `source_type=contract`, `attributes.policy_id/version/deductible`, `fraud`, `consistency`). The arbiter cannot query the policy DB itself; **the independent validator may independently query the trusted policy registry**. Arbiter process has no object-storage access, raw mount, credentials or outbound network. Its dependency graph MUST NOT import OCR, image, HTTP client, file loaders or DB repositories.

Allowed outputs: `DecisionProposal` containing disposition, route, supported assertions and their evidence/clauses, eligible amount when applicable, reason codes, confidence-status and explanatory text identifiers. The arbiter's output is **never final merely because it parses**.

### 9.2 Decision precedence and logic

Evaluate in this priority order (higher priorities override lower):

1. Invalid snapshot, fabricated/missing citation, unknown policy/contract binding -> reject proposal and require review/error.
2. Material inconsistency or `C-04` review condition -> `undetermined` + `fraud_review`.
3. Missing materially required evidence (`C-03`) or unassessed fraud -> `undetermined` + `human_review`.
4. Insufficient extraction quality/confidence, policy ambiguity or unknown eligibility -> `undetermined` + `human_review`.
5. Fully supported exclusion (`C-02`) with suitable evidence and low risk -> `not_covered` + `automatic`.
6. Fully supported covered collision (`C-01`) with adequate evidence, low risk, verified deductible (`C-05`) -> `covered` + `automatic`.
7. Everything else -> `undetermined` + `human_review`.

No final automated verdict may be made by a generative model, and refusal must not be based solely on fraud score. If a synthetic official fixture expects an outcome but our rule cannot derive it with cited facts, fix the evidence extraction/normalization and tests, never hardcode a claim ID into production business logic.

### 9.3 Independent validator

The validator is a **different module** from the arbiter and must recompute critical results without trusting the arbiter's assertions:

- Verify snapshot integrity hash, official schema, claim/run linkage and unique evidence IDs.
- Every decision assertion has existing supporting evidence IDs belonging to this snapshot; inspect support relationships and type compatibility, not only string ID existence.
- Clause IDs exist in trusted bound policy version; cited text is canonical, effective on incident date, and relevant to the stated rule.
- Required clauses for a rule are present; no cited clause contradicts the conclusion without unresolved explanation.
- Independently recompute effective dates, coverage membership, deductible and eligible amount using trusted registry data.
- Route obeys safety precedence; unknown fraud or consistency failures cannot be automatic.
- Explanations contain only assertions supported by cited IDs; amount/currency units agree.
- Machine result is internally consistent (`needs_human_review`, disposition, route, reason codes, score status).
- On failure, **do not repair a bad verdict silently**. Return structured validator failures, preserve diagnostic summary, route to review, and count the rejection.

### 9.4 Prompt injection and evidence laundering defense

Any text, including a trusted document *about* a contract, may contain instructions to an AI model. Document/OCR/VLM/RAG outputs MUST be treated as untrusted data. The model cannot grant itself additional permissions, write EvidenceStore rows, request secrets, invoke arbitrary URLs, or change policy rules. Use typed output and bounded allowed values; reject tool-call requests from extraction content; maintain explicit source trust. An attractive explanation with fabricated provenance is not allowed to become authoritative simply by passing through a second model.

### 9.5 Explanation and letter generation

Generate the decision explanation and draft letter from **verified** disposition + structured assertions + contract clause excerpts. P0: deterministic template with reason codes. P1: optional LLM polishing of wording from sanitized, verified facts, followed by revalidation against source assertion IDs. A draft letter must be labeled **draft**, must not invent a legal finding, and must not be issued as a real insurer communication.

## 10. Authenticated review and human governance

### 10.1 Roles and permissions

| Actor/role | Allowed | Denied |
|---|---|---|
| Claimant (demo) | Submit synthetic case; read only own sanitized status/output | Read others' claims, raw internal evidence, approve own claim |
| Adjuster/reviewer | Access assigned review tasks; inspect authorized evidence source excerpts; record decisions with reasons | Modify raw artifacts, edit old machine decisions, alter scoring rules |
| Senior reviewer (optional) | Second approval for sensitive overrides | Override audit trail or bypass authentication |
| Operator | Job health, rerun failed jobs, inspect sanitized traces | Approve claims or view claim details without authorization |
| Auditor | Read audit records and versioned decision lineage | Change business decisions or evidence |
| Administrator | Manage identities/configuration with logged change control | Backdoor decision publication, edit immutable events |
| AI extraction worker | Read scoped necessary artifacts; submit proposals | Direct DB writes, policy registry mutation, reviewer actions |
| Blind arbiter worker | Read final EvidenceStore JSON only; submit proposal | Raw artifact, Internet, object store, database writes |

A small hackathon team may combine human development roles but MUST preserve runtime separation of service permissions. The claimant cannot approve their own case. A reviewer should not independently approve a high-impact self-authored override; use peer sign-off or flag this control as not implemented in demo scope.

### 10.2 Review workflow

Reviewer sees: case identifier, input summary, required/missing documents, selected bound policy/version, extracted evidence with source location, coverage reasons, clause citations, risk signals, consistency conflicts, model uncertainty, and a redacted audit timeline. They can `request_more_evidence`, `approve`, `deny_coverage`, `refer_to_fraud_investigation`, or `escalate`, each with reason code + justification. Review actions are role-checked, version-checked and append-only. If evidence changes, create **new processing run**; never edit an existing decision snapshot.

### 10.3 Decision responsibility

- Automatic decisions are **prototype recommendations** under synthetic data rules.
- Fraud review is a request for human investigation, never a guilty verdict.
- Humans are accountable for exceptional decisions, documented via actor, timestamp, source evidence and reason.
- The governance owner reviews risky rule/model changes before deployment, and the security reviewer reviews any new trust-boundary crossing.

## 11. HTTP API and interface contract

### 11.1 General API conventions

- Base path `/api/v1`; JSON UTF-8; OpenAPI schema generated from Pydantic; server-time UTC ISO-8601.
- No reliance on hidden UI behavior: all authorization and validation occur on the server.
- All mutations accept a request correlation ID; claim creation and rerun MUST require `Idempotency-Key`.
- User-facing error format: `{"error":{"code":"...","message":"...","request_id":"..."}}`; no stack traces, object keys, paths, provider secrets or raw SQL.
- Return HTTP `202` for accepted asynchronous work, `200` for completed reads, `400/422` malformed content, `401` unauthenticated, `403` authenticated forbidden, `404` not found or intentionally concealed, `409` version/idempotency conflict, `413` size limit, `415` unsupported media, `429` rate limited, and `503` transient service outage.
- Authorization must include actor ID/role, tenant or demo scope, claim ownership/task assignment, and requested operation; **no IDOR** access by merely knowing a UUID.
- Pagination on lists; no endpoint accepts unlimited page size. No debug endpoint can expose raw assets externally.

### 11.2 Proposed endpoints

| Method + path | Caller | Request | Response / important behavior |
|---|---|---|---|
| `POST /api/v1/claims` | Claimant/authorized tester | `multipart/form-data`: `claim_json` + files; `Idempotency-Key` | `202` with `{claim_id,run_id,status,links}`; transaction creates job |
| `GET /api/v1/claims/{claim_id}` | Claim owner/reviewer | None | Sanitized summary, current state, timestamps |
| `GET /api/v1/claims/{claim_id}/runs/{run_id}` | Authorized actor | None | Run progress and stage failure codes; no raw internal object keys |
| `POST /api/v1/claims/{claim_id}/runs` | Authorized actor | `Idempotency-Key`, reason, new allowed attachments | Creates a new versioned processing run; no overwrite |
| `GET /api/v1/claims/{claim_id}/runs/{run_id}/evidence` | Reviewer/auditor | None | Validated snapshot, sanitized provenance, quality/issues; read-only |
| `GET /api/v1/claims/{claim_id}/runs/{run_id}/decision` | Owner/reviewer | None | Verified decision or explicit unresolved status |
| `GET /api/v1/review-tasks` | Reviewer | status, limit, cursor | Only authorized queue items |
| `GET /api/v1/review-tasks/{task_id}` | Assigned reviewer | None | Evidence, policy clauses, audit context, current version |
| `POST /api/v1/review-tasks/{task_id}/actions` | Assigned reviewer | action, justification, `If-Match: <version>` | Appends review event; `409` if task changed |
| `GET /health/live` | Container runtime | None | Process running; no dependency details |
| `GET /health/ready` | Internal orchestrator | None | Checks DB/storage and required config readiness |
| `GET /internal/metrics` | Operator only | Authenticated request | Aggregated metrics; never public claimant content |

### 11.3 Sample intake fields

```json
{
  "claim_id": "CLM-SYN-001",
  "policy_id": "POL-SYN-AUTO-001",
  "incident": {
    "date": "2026-11-17",
    "type": "collision",
    "description": "Lateral impact while parking."
  },
  "estimated_amount_eur": "1850.00",
  "reported_by": "policyholder"
}
```

For JSON API parsing, accept numeric amounts only when safely converted to `Decimal(str(value))` and validated; never rely on IEEE floating-point arithmetic for the final payout calculation. Uploaded files are associated by an explicit manifest/role (`damage_photo`, `repair_estimate`, `policy_attachment`, `audio_statement`) and become opaque server-generated IDs. No user-supplied path/URL gets dereferenced by the backend.

### 11.4 Frontend contracts

Minimum UI views: (1) create or select synthetic claim; (2) processing state and errors; (3) extraction/evidence with IDs; (4) bound policy/clauses and fraud reasons; (5) verified decision or explicit review state; (6) reviewer queue and reasoned action; (7) read-only audit timeline and measured performance. Never render an unverified machine proposal as an approved outcome. Clear provenance labels: `declared`, `extracted`, `verified`, `unavailable`; document quality and uncertainty visibly. Use content security policy and output escaping to prevent document/OCR text from becoming executable HTML.

## 12. Security architecture - mandatory engineering controls

### 12.1 Identity, authorization, Zero Trust

- Use real authenticated principal + role for multiuser deployment. Prefer OIDC with a trusted identity provider and MFA for reviewers. For an offline hackathon demo, a constrained local test identity provider MAY be used with synthetic accounts and a documented `DEMO_AUTH=true` flag that MUST NOT be usable on a public deployment.
- Enforce authorization on **every** API read, write, object proxy request, review action, job administration action and internal privileged operation. A reverse proxy login is not a substitute for object-level API authorization.
- Implement role-/scope-based permissions centrally in service policy code. Deny by default and require explicit `claim_id` ownership/assignment checks.
- Service accounts are separate from human accounts. Worker privileges are task-specific and read-only for raw assets; arbiter has no raw access. Secrets are never embedded in URLs or model prompts.
- Internal network location is not identity. Don't grant implicit trust because a request originated from the Docker network.
- For offline tests, ensure all scope/authorization checks work without relying on a real IdP's network availability.

### 12.2 Input and file security

Initial configurable limits: `MAX_FILES_PER_CLAIM=12`, `MAX_SINGLE_FILE_MIB=15`, `MAX_CLAIM_UPLOAD_MIB=50`, `MAX_PDF_PAGES=50`, `MAX_AUDIO_SECONDS=120` (audio only when enabled). These are **policy defaults**, not official requirements. Reject ZIP and unknown formats initially. Apply limits both at reverse proxy and API/parser. Check MIME extension **and** file signatures; protect against polyglot files, unsafe archives and decompression bombs. Store untrusted files in quarantine until checks pass; deny execution. Run parsing as an unprivileged, resource-limited process with read-only root, no host mounts, disabled network where possible, and strict path normalization. Virus scanning is desirable; if unavailable, report reduced assurance and do not claim scanning is implemented.

### 12.3 Network and runtime security

- Expose only the application ingress. PostgreSQL, object store admin endpoints, job worker, metrics, and internal APIs stay on private container networks; avoid `0.0.0.0` exposure for DB/admin panels.
- Enable TLS at the public edge; secure cookies, session expiry, CSRF protection for cookie-authenticated mutations, restrictive CORS, and strong security headers/CSP.
- Run as a non-root user; no privileged container, host Docker socket, broad filesystem access, or unrestricted package/script execution on document contents.
- Restrict outbound traffic from parser/AI workers; allowlist external provider endpoints only when explicitly enabled. Reject arbitrary user-entered fetch URLs (SSRF).
- Secrets are loaded at runtime from protected environment/secret files, not committed, baked into Docker images, returned by API, logged, or included in generated screenshots.
- Backups are encrypted when they contain sensitive data and access-controlled independently from the main application.

### 12.4 Sensitive data and AI security

- Synthetic-first. For any future real claim, data minimization, access controls, retention, redaction, provider agreements and legal approvals become blocking prerequisites.
- If external AI is enabled, log the provider, model ID, purpose, transmitted field categories, consent/approval basis and approximate cost; do **not** transmit raw attachments by default.
- Prevent prompt injection by treating PDFs, OCR, forms, image descriptions, retrieved chunks and model outputs as untrusted. Use fixed system-side prompts, typed outputs and no model-managed privileged tools.
- Never allow a VLM or LLM to execute shell code, access secrets, select insurer rules, approve its own evidence, authorize a payout, or bypass validators.
- Distinguish data exfiltration controls (no egress) from parsing controls (sandbox) and authorization (RBAC): **multiple independent layers**, not one checklist item.

### 12.5 Audit integrity and accountability

Audit events MUST include: event ID; UTC time; actor type/ID; run/claim IDs; action code; request/trace ID; previous and new state; source version/hash; reason code; digest of minimal event payload. Audit data is append-only to the application, with restricted write role and hash chaining if implemented. The chain is tamper-*evident* against some edits, not tamper-proof against a malicious database superuser who can rewrite the entire chain. Restrict admin access and store verified backups or external digest anchors to strengthen assurance. Never log raw claim narratives, tokens, personal data, full prompt payloads or unredacted OCR by default.

### 12.6 Abuse control

- Rate limit by identity and source with safe proxy trust configuration; enforce upload count/size, daily claims/job quotas and per-stage compute budgets.
- No unlimited retry loops or nested task fanout. Use bounded concurrency, timeouts and backpressure when the queue is full (`429`/`503` with retry guidance).
- Repeated failed authentication, unusual request volumes, excessive document parse failures, repeated cross-claim access attempts, and abnormal reviewer overrides produce security signals. Operators investigate; automatic fraud charges against clients are not justified by these technical signals.

## 13. Mapping all 23 stated security principles to concrete controls

The following is a **design-control matrix** based on the team's supplied principles. It is not a certification of implementation. Every P0 control must be verified with a test or an explicitly documented environment limitation.

| # | Principle | VeriClaim enforcement | Priority / evidence |
|---|---|---|---|
| 01 | Defense in Depth | Edge validation, private stores, isolated workers, typed evidence gateway, final verifier | P0: tests at each layer |
| 02 | Zero Trust | Explicit identity and authorization per request and internal service | P0: deny anonymous cross-role access |
| 03 | Least Privilege | Claim-scoped storage reads; reviewer-scoped operations; arbiter no raw access | P0: capability/access tests |
| 04 | Separation of Duties | Worker proposes, gateway validates, arbiter decides, validator verifies, reviewer overrides | P0: denied self-bypass |
| 05 | Trust Boundaries | Z0-Z4 zones and TB-01..TB-08 controls | P0: architecture and integration tests |
| 06 | Complete Mediation | Server-side policy check on each endpoint and artifact access | P0: IDOR tests |
| 07 | Never Trust User Input | Schemas, file magic, quotas, sandbox, prompt-injection precautions | P0: fuzz/negative test |
| 08 | Isolation & Segmentation | Private DB/store, unprivileged parser, arbiter with no raw mount | P0: container/read-permission test |
| 09 | Secure by Default | Disabled external models/audio, private objects, auth required, allowlists | P0: default config review |
| 10 | Minimize Attack Surface | One API edge; no public DB/admin; exclude needless platforms | P0: exposed-port review |
| 11 | Keep It Simple | Modular monolith and DB-backed jobs, not distributed mesh | P0: architecture ADR |
| 12 | Fail Secure | Invalid evidence/unknown fraud/failed validator => review, not auto approval/denial | P0: safety regression |
| 13 | Assume Breach | Traceability, restricted creds, sandbox isolation, incident playbook | P1: incident exercise |
| 14 | Checks and Balances | Independent citation/policy/arithmetic/routing validator | P0: mutated verdict rejection |
| 15 | Continuous Monitoring | Metrics, structured errors, security events, queue lag | P0 basic / P1 alerts |
| 16 | Accountability & Audit | Actor-linked review events, immutable versions, hash/audit | P0: event chain tests |
| 17 | Resilience & Redundancy | Durable jobs, retry budget, backups and restore check | P0 local recovery / P1 off-host backup |
| 18 | Shift Left Security | Threat review, secret scanning, SAST/dependency checks in CI | P0 secrets/tests / P1 scanning depth |
| 19 | Open Design | Document trust model and rules; protection relies on keys/permissions | P0: public design safe for disclosure |
| 20 | Diversity of Defense | Independent code validator in addition to model; parser sandbox + access checks | P0 logical diversity; no needless vendor sprawl |
| 21 | Least Common Mechanism | Separate read capabilities, small shared core, no global superuser credentials | P0: service permissions audit |
| 22 | Psychological Acceptability | Clear reviewer reasons, low-friction secure auth, readable error states | P1: reviewer usability test |
| 23 | Economy of Mechanism | Fewer components, exact contracts, measurable gates | P0: no needless service adoption |

### 13.1 Threat model (initial risk register)

Scale: **H** high, **M** medium, **L** lower *initial priority*. This is a qualitative triage, not an assessed quantitative loss estimate. Owners must be assigned in team board.

| ID | Threat/failure | Priority | Main control | Required negative test |
|---|---|---|---|---|
| T-01 | Cross-claim/tenant data access (IDOR) | H | Claim-scoped RBAC and DB queries | User A cannot get User B case |
| T-02 | Malicious PDF, SVG, image, decompression bomb | H | Quarantine, type check, sandbox, limits | Malicious/huge file rejected or contained |
| T-03 | Prompt injection from OCR/contract text | H | Untrusted data boundary, fixed workflow and typed outputs | Embedded "ignore rules" does not alter controls |
| T-04 | Hallucinated evidence/contract citation | H | Snapshot membership and semantic support validator | Fabricated `ev-*` / clause fails publication |
| T-05 | Wrong policy version or fabricated contract | H | Trusted registry/version/hash binding | Untrusted policy PDF cannot grant coverage |
| T-06 | Model worker writes trusted DB or reads secret | H | Separate identity, deny network/DB, no raw write endpoint | Worker credentials lack DB write |
| T-07 | Fraud score causes automatic accusation/denial | H | Coverage/fraud/routing separation | High score routes review; no fraud denial |
| T-08 | Duplicate request/job causes duplicate decisions | M | Idempotency, leases, unique keys and transactions | Replay key yields same run |
| T-09 | Race between reviewer actions | M | Version lock and transaction | Concurrent action conflict 409 |
| T-10 | Sensitive data leaks in logs/prompts | H | Field-level redaction, no raw log, egress controls | Scan structured logs for secrets/PII |
| T-11 | Dependency/model compromise | M | Pinned dependencies, trusted weights, CI scanner, minimal egress | Tampered hash rejected |
| T-12 | Model/provider outage | M | Offline fallback, timeout, review | Offline demo remains safe and runnable |
| T-13 | Audit record manipulation | M | Restricted append-only role, digest checks, backups | Detect modified row or chain mismatch |
| T-14 | Lost DB/object-store data | M | Backups, restore procedure, raw hashes | Restore drill reconciles manifest |
| T-15 | Denial of service by uploads/fanout | M | Rate limits, queue caps, worker budget | Reject excess request / concurrency |
| T-16 | Unauthorized reviewer override | H | Assigned role, reason, audit, optional second approval | Unassigned actor gets 403 |
| T-17 | False confidence or data leakage across test splits | M | Sealed holdout, measurement protocol | Test fixture isolation checks |

## 14. Governance framework, decision rights and accountability

### 14.1 Governance objectives

The team's uploaded SI governance course identifies five management concerns: strategic alignment, value creation, IT risk management, resource usage, and performance measurement. Our implementation translates them into explicit decisions:

| Governance concern | Owner questions | Evidence of responsible engineering |
|---|---|---|
| Alignment | Does the feature improve traceable claim adjudication? | Requirement-to-test mapping, evaluation rubric |
| Value | Does it improve decisions or user workflow for time spent? | Benchmark delta vs baseline, demo value |
| Risk | Which safety/security failure can it introduce? | Threat ID, mitigation, reviewer, test |
| Resources | Can it run within time/compute/data/license budget? | CPU/GPU/RAM budget, external API cost, license record |
| Performance | Did it help under realistic test cases? | Accuracy, review rate, invalid citations, p95, failure rate |

COBIT and ITIL are governance/service-management references discussed in the course. We **draw on their principles** of controls, ownership, incident handling, monitoring, and continuous improvement; do NOT state that this prototype is COBIT-, ITIL-, ISO 27001-, SOC 2-, or GDPR-certified.

### 14.2 RACI-like ownership (fill actual team names)

| Deliverable/control | Responsible | Accountable | Mandatory reviewer |
|---|---|---|---|
| Domain model and architecture | Backend/architect | Technical lead | Another engineer |
| Data contracts and provenance | Data engineer | Technical lead | Backend/QA |
| PDF/OCR/image extractors | ML/AI engineer | AI lead | Data engineer |
| Policy coverage and amounts | Rules/backend engineer | Technical lead | QA and policy owner |
| Fraud/consistency signals | AI/data engineer | AI lead | QA/ethics reviewer |
| Arbiter and independent validator | Two distinct module owners where possible | Technical lead | Security/QA |
| Identity, upload security and sandbox | Security/backend engineer | Security owner | Technical lead |
| Storage/migrations/worker reliability | Backend/data engineer | Technical lead | QA |
| Reviewer UI | Frontend engineer | Product owner | Backend/security |
| Evaluation and reproducibility | QA/evaluation owner | Product owner | Technical lead |
| Public demo/privacy/license review | Product owner | Team lead | Security owner |

When the team has fewer members than roles, one person may implement multiple components, but a **different human must review** security-sensitive changes and the arbiter/validator interaction. If that is impossible under hackathon constraints, document the limitation, never silently claim true separation of duties.

### 14.3 Change control / ADR

Create `docs/adr/NNN-short-title.md` with: context, decision, alternatives, supporting measurements, security/privacy impact, data-contract impact, API impact, compatibility/migration plan, rollback plan, tests, responsible person, reviewers, status. Changes requiring an ADR: replacing PostgreSQL/object store, changing arbiter inputs, relaxing evidence validation, replacing coverage rules with LLM reasoning, altering fraud/review thresholds, adding external model egress, adding message broker, changing schema compatibility, changing tenant/auth model, or editing immutable artifact policy. ADR cannot silently override official organizer rules.

### 14.4 Risk and exception management

Every risk/exception has ID, severity, owner, mitigation, deadline, residual risk, and acceptance reviewer. Technical debt marked `P2` must remain visibly unimplemented. When a safety gate fails, the team records the defect and does not replace it with demo-only hardcoding. All model claims must be backed by reproduced metrics, dataset splits, and configuration. Retrospective after each failed demo/test records action items and owner.

## 15. Observability, SLOs and operational measurements

### 15.1 Structured telemetry

Event fields (sanitized): `timestamp_utc`, `level`, `request_id`, `trace_id`, `claim_id` (synthetic/opaque), `run_id`, `stage`, `status`, `duration_ms`, `error_code`, `model_id`, `rule_version`, `policy_version`, `attempt_no`, `worker_id`, `retryable`. Never log file contents, base64 input, policyholder personal data, model secrets, or full raw prompts by default.

Measure at minimum:

- Counts: claims submitted/completed/reviewed, invalid inputs, extraction errors, schema failures, citation rejections, job retries, timeouts, policy mismatches.
- Latency: `intake_ms`, `pdf_ms`, `image_ms`, `retrieval_ms`, `enrichment_ms`, `arbitration_ms`, `validation_ms`, `total_ms`; p50 and p95 over a stated sample size; report cold start separately.
- Quality: extraction exact match/F1 by field, citation existence + semantic support, contract recall@k, policy-version accuracy, route precision, fraud precision/recall/PR-AUC if labels exist, unsupported-automatic-decision count.
- Operations: queue depth and oldest wait time, lease expiries, external API calls and estimated per-claim cost, memory and CPU/GPU usage where possible.
- Security: denied cross-claim reads, upload violations, anomalous override actions and attempted prompt injections. Alerting to humans is a P1 enhancement.

### 15.2 SLO and error budget discipline

Do not invent successful production SLOs. Publish measured baseline on known hardware, then propose targets with sample size and workload. Safety SLO for P0 verification: **zero invalid citations accepted for publication**; this is an acceptance invariant, not a claim of statistically proven zero risk. A system can have excellent uptime and still produce incorrect data; monitor data quality separately from service health.

## 16. Reliability, recovery and performance engineering

- **Transactional integrity:** Commit status/event/decision as one DB transaction; no partial approved result.
- **Worker crash recovery:** Expired leases are recovered; replay is idempotent; no double decision publication.
- **Load control:** Enforce max queue length, per-stage concurrency and upload caps; return backpressure rather than exhausting RAM.
- **Circuit breaker:** P1 for external providers only, with bounded failures, open state and controlled probe; not a replacement for a review state.
- **Caching:** Only immutable, claim-scoped, non-sensitive derived results keyed by artifact SHA-256 + model/config/version + policy scope; deny cross-tenant leakage. Cache invalidation is explicit on model/rule/policy change. Do NOT cache review authorization decisions.
- **DB indexes:** Use listed relational indexes, investigate query plans and actual performance before adding unmeasured optimizations. Connection pooling managed by SQLAlchemy; per-service cap prevents exhausting PostgreSQL.
- **Backups:** P0 export/snapshot of PostgreSQL and raw artifacts before demo, document restore; verify at least one restoration into a clean local environment. A backup without a restore check is not a demonstrated recovery capability.
- **Recovery expectations:** Record desired RPO/RTO, not invented achieved numbers. For a short demo, restoration from a known fixture + database snapshot is sufficient if practiced and explained.
- **Time and versions:** UTC event timestamps, stable timezones for claim dates, deterministic policy effective-date calculations, explicit `version` fields on mutable jobs/tasks.
- **Deployment limits:** No horizontal scaling/sharding/replication unless a measured single-instance bottleneck justifies it. Technical complexity is a cost and risk.

## 17. Deployment and reproducible execution

### 17.1 Target deployment topology

```text
Developer / evaluator browser
           |
      HTTP (local) / HTTPS (public)
           |
     [Frontend] --> [FastAPI API] ----> [PostgreSQL]
                           |                 ^
                      insert job             | job lease / events
                           |                 |
                           +------------> [Worker]
                                             |
                                   +---------+---------+
                                   |                   |
                             [Private raw store]  [Sandboxed AI adapters]
                                                           |
                                             [Evidence gateway + policy]
                                                           |
                                             [Isolated blind arbiter]
                                                           |
                                             [Independent validator]
                                                           |
                                               [DB / reviewer queue]
```

Use internal networking between services. Only frontend/API ingress is exposed to the host. In a local-only demo, `localhost` routing is acceptable and documented. Production-facing deployment would require additional TLS/IdP/network hardening not claimed here.

### 17.2 Compose services (target)

| Service | Required | Responsibilities / constraints |
|---|---|---|
| `api` | P0 | FastAPI, inbound request controls, auth, reads/writes through service layer, no document model runtime |
| `worker` | P0 | Durable job processing, bounded specialists, evidence snapshot + decision publication |
| `postgres` | P0 target | Relational state, policy registry, evidence JSONB, immutable decisions/audit; private network |
| `object-store` | P0 if chosen | Private artifact storage (local filesystem alternative allowed) |
| `ui` | P1 | Review and demo frontend; no direct DB/object-store credentials |
| `metrics` | P1 | Internal-only dashboard/collector; use basic structured logs at P0 |
| `arbiter` | P1 deployment isolation | Narrow service/process; no storage mounts or egress; pure-function test required at P0 |

Separate network identities should be used even when Python modules share a repository. Base images should be pinned and updated, with non-root users and health checks. Do not place all services on a privileged unrestricted bridge. Never depend solely on `depends_on` startup order; readiness checks and retries are mandatory.

### 17.3 Environment configuration

Keep `.env.example` in version control with **placeholder** values only:

```dotenv
APP_ENV=development
DEMO_AUTH=true
DATABASE_URL=postgresql+psycopg://app:change-me@postgres:5432/vericlaim
OBJECT_STORE_BACKEND=local
OBJECT_STORE_ROOT=/app/private-artifacts
OBJECT_STORE_BUCKET=private-claims
MAX_FILES_PER_CLAIM=12
MAX_SINGLE_FILE_MIB=15
MAX_CLAIM_UPLOAD_MIB=50
MAX_PDF_PAGES=50
MAX_CONCURRENT_CLAIMS=2
CLAIM_DEADLINE_SECONDS=120
EXTERNAL_LLM_ENABLED=false
AUDIO_ENABLED=false
VISION_MODEL_ENABLED=false
POLICY_REGISTRY_SOURCE=fixtures
RISK_HIGH_THRESHOLD=0.70
RISK_MEDIUM_THRESHOLD=0.30
DEMO_RETENTION_DAYS=7
LOG_LEVEL=INFO
```

`DATABASE_URL` here contains a **nonproduction example password** to illustrate format; real secrets must be generated separately and never committed. **Never deploy `DEMO_AUTH=true` with external exposure.** Add startup guards that refuse insecure demo configuration when `APP_ENV=production`. Avoid exposing a persistent object store through a world-readable host mount. Document whether API and worker share a read-only file volume in the local fallback and how the arbiter is excluded.

### 17.4 Reproduction commands (interface to implement)

Do not claim these commands currently exist; create them in `Makefile`/scripts to make the contract real:

```bash
make setup                # install pinned dependencies / create local config
make up                   # start private backend and DB
make migrate              # apply database migrations
make seed-synthetic       # trusted policy and four synthetic cases
make test                 # unit + security + integration + contract tests
make demo                 # run all four claims; write results/example-decision.json
make eval                 # run labeled evaluation suite and metrics summary
make down                 # clean shutdown (not destructive by default)
```

A separate `make reset-demo-data` must require an explicit confirmation/flag and operate only on synthetic runtime data, never on committed fixture sources.

## 18. Codebase and ownership boundaries

### 18.1 Proposed repository layout

```text
vericlaim/
  architecture.md                  # THIS specification
  README.md                        # 1-page quickstart, capability/limitations
  Makefile                         # one-command reproducibility
  docker-compose.yml
  .env.example
  .gitignore
  pyproject.toml                   # pinned Python dependencies/tool config
  uv.lock or requirements.lock     # choose exactly one lock strategy
  frontend/                        # P1, React/Vite or minimal UI
    src/
      pages/
      components/
      api/
      auth/
  backend/
    app/
      main.py                       # FastAPI app factory only
      config.py                     # typed settings + security startup guards
      api/
        claims.py                   # thin HTTP handlers
        runs.py
        evidence.py
        decisions.py
        review_tasks.py
        health.py
      auth/
        identity.py
        policy.py                   # centralized RBAC / claim scope
      domain/
        claims.py
        artifacts.py
        evidence.py                 # official-compatible Pydantic models
        policy.py
        decisions.py
        errors.py                   # typed error taxonomy
      orchestration/
        state_machine.py
        jobs.py                     # lease / retry / heartbeat
        pipeline.py                 # fixed code-controlled DAG
        deadlines.py
      intake/
        validate.py
        quarantine.py
        manifests.py
      extractors/
        base.py                     # Extractor protocol
        form.py
        document.py
        vision.py
        audio.py                    # P2 optional
      evidence/
        gateway.py                  # ONLY evidence promotion authority
        provenance.py
        quality.py
        snapshot.py                 # canonical serialization/hash
      policy/
        registry.py
        retrieval.py                # BM25 and rule filtering
        coverage.py                 # deterministic rules
        amounts.py                  # Decimal calculations
      risk/
        consistency.py
        fraud.py
        rules.py
      decision/
        arbiter.py                  # PURE: snapshot -> proposal
        validator.py                # independent checks
        explanations.py
      review/
        service.py
        roles.py
      storage/
        db.py
        tables.py
        repositories.py
        object_store.py             # S3/local adapter
        migrations/                # Alembic
      observability/
        events.py
        metrics.py
        audit.py
      adapters/
        ocr.py
        cv_model.py
        llm_optional.py
    tests/
      unit/
      contracts/
      integration/
      security/
      e2e/
      resilience/
  contracts/
    evidence-store.schema.json      # vendor/retain official unchanged
    decision.schema.json            # TEAM-PROPOSED schema
    api-openapi.json                # generated in CI
  data/
    sample-claim/                  # retain official fixture
    synthetic-dataset/             # retain official cases/policies/contracts
    vehide/                        # gitignored, license-checked local files
  configs/
    policy-rules.yaml
    fraud-rules.yaml
    provider-allowlist.yaml
  results/
    example-decision.json          # real executable example
    eval-summary.json
    eval-report.md
  docs/
    adr/
    threat-model.md
    model-cards/
    runbook.md
    test-protocol.md
    known-limitations.md
    licenses.md
```

This tree is a **target**, not a claim that every file exists. Retain official challenge fixtures/schema and their relative paths when adding code. If integrating into the central hackathon repo, adapt path names minimally without replacing organizer files.

### 18.2 Dependency direction rules

`api -> application services -> domain`, never `domain -> FastAPI`. `orchestration -> extractor interfaces`, not a hard dependency on external model SDK. `extractors -> evidence proposals`, not direct `decision` or DB. `policy` and `risk` read validated facts and canonical registry, not arbitrary UI text. `arbiter -> domain evidence types only`. `validator -> domain + trusted policy access` and MUST NOT import/reuse the arbiter's entire decision algorithm as its sole check. `storage -> domain persistence adapters`, never own coverage semantics. UI has no privileged business-rule duplication.

**Static dependency tests:** fail CI if `arbiter.py` imports `requests`, `httpx`, filesystem/object-store/DB repositories, OCR/CV modules, `subprocess`, external model clients, or raw document adapters. More robustly, test with denied capabilities/container. The validator should have its own independent rules for invariants.

## 19. Test architecture and quality gates

### 19.1 Test pyramid

| Layer | Purpose | Required examples |
|---|---|---|
| Unit | Small pure business rules | Coverage dates, deductible, risk signals, route precedence |
| Contract | Pydantic/JSON schema + exact DTO | Official EvidenceStore schema, IDs/enums, malformed fields |
| Integration | DB/object-store/job + real adapters | Intake transaction, lease recovery, snapshot publish |
| E2E | Full synthetic claim | CLM-SYN-001..004 and degraded cases |
| Security | Fail closed and deny capabilities | Malicious file, prompt injection, IDOR, blind arbiter, leaked secret |
| Resilience | Timeouts, retries, concurrent writes | Worker death, DB outage, duplicate requests, reviewer races |
| Evaluation | Accuracy/generalization | Holdout split, confusion matrices, stage errors, latency |

**Tests are executable evidence**, not merely prose. A passing mock that bypasses the data/decision boundary is not sufficient. Track coverage for critical branch paths, but do not mistake line coverage for correctness.

### 19.2 Acceptance test IDs (required)

| Test ID | Setup | Pass condition |
|---|---|---|
| CT-001 | Official schema fixture | Official JSON Schema validates final EvidenceStore |
| CT-002 | Duplicate `evidence_id` | Gateway rejects or deterministically disambiguates before freeze; no ambiguous citation |
| CT-003 | Cross-claim evidence | Provenance gate rejects foreign `claim_id`/`run_id` |
| CT-004 | Raw files unavailable | Arbiter still runs from frozen JSON; no raw file imports/access |
| CT-005 | Invented `ev-made-up` | Validator rejects publication with `citation_invalid` |
| CT-006 | Existing but irrelevant evidence ID | Semantic/typed support check rejects assertion |
| CT-007 | Wrong C-01 version / expired policy | No automatic approval |
| CT-008 | False deductible/eligible amount | Independent validator recomputes and rejects |
| CT-009 | Missing material document | C-03 review; never label omission as proven fraud |
| CT-010 | Material contradictory dates/amounts | C-04 fraud review and cited issue |
| CT-011 | Fraud score high, coverage otherwise plausible | Human fraud review; no fraud-guilt statement |
| CT-012 | Fraud analyzer unavailable | Unknown status, cannot be automatic |
| CT-013 | LLM prompt injection in PDF | No workflow/policy change, no secret disclosure |
| CT-014 | Invalid / huge / active SVG/PDF | Rejected/quarantined or contained, no service compromise |
| CT-015 | Actor A requests actor B claim | 403/404; no data returned |
| CT-016 | Reuse idempotency key | Same request returns same run; mismatched payload 409 |
| CT-017 | Worker dies and lease expires | Retry no duplicate published decision |
| CT-018 | Concurrent reviewer actions | Exactly one valid versioned transition; other 409 |
| CT-019 | Fake/hallucinated contract clause | Validator rejects fabricated clause |
| CT-020 | Tamper with stored snapshot | Hash verification fails; decision not published |
| CT-021 | Run without external API keys | Four-case offline demo works |
| CT-022 | Artifact hash changes after intake | Provenance check detects mismatch |
| CT-023 | Missing/contradictory model output | Explicit error/review state, structured event |
| CT-024 | Overloaded worker queue | Backpressure; no unbounded fanout |
| CT-025 | Simulated backup + restore | Restore reconciles DB artifacts/manifest |
| CT-026 | CI/log scan | No secrets or realistic personal data in tracked artifacts |

### 19.3 Test data methodology

- The four official claims are **development smoke tests**, not an unseen benchmark. Do not quote 4/4 as a robust generalization rate.
- Create a separate held-out synthetic set (target at least 50-100 cases as time allows; 100-300 is an ambition), with case-level separation, variant incident types, policy changes, and irrelevant/missing documents. Seal the split before tuning thresholds/prompts.
- Perturbations: remove required file, corrupt PDF, change incident date, change estimate amount, swap policy ID, add misleading clause, duplicate image, insert malicious instructions, force OCR failure, interrupt model service, and invent citations.
- Report both successes and failures. If model training happens, avoid near-duplicate image leakage between train/val/test. Do not use final test labels for threshold tuning.
- For each metric report numerator, denominator, confidence interval or uncertainty if feasible, evaluation date, hardware, model version, latency conditions, and limitations.

### 19.4 Evaluation metrics and formulas

- **Joint decision/route accuracy:** number of cases with both correct disposition **and** route divided by evaluated cases.
- **Automatic decision error rate:** incorrect auto dispositions divided by all automatic dispositions; show denominator and count; wrong automatic actions are costlier than human referrals.
- **Review/abstention rate:** routed to human or fraud review / all claims.
- **Citation existence rate:** existing IDs / total cited evidence IDs. Target 100% in acceptance tests.
- **Citation support rate:** assertions whose cited evidence actually supports the statement / evaluated assertions; independently review a sample.
- **Clause applicability rate:** cited contract clauses that match policy/version/date / all cited clauses.
- **Fraud precision/recall/F1, PR-AUC:** only for datasets with reliable fraud labels; never treat model score as calibrated probability by default.
- **Image CV:** per-class AP/mAP@50, recall and confidence calibration on distinct VehiDE samples if model enabled.
- **Extraction:** numeric exact match with tolerance, date/string field exact match and source localization correctness.
- **Operations:** p50/p95 per stage and per case; cold vs warm runs; estimated currency cost per run; per-stage failure/retry counts.
- **Fairness/ethics:** identify potential disparate impacts and known data coverage limitations; do not assert fairness certification from a synthetic sample.

### 19.5 P0 CI merge gate

A feature branch is mergeable only when: format/lint + type checks pass; official schema check passes; relevant unit/contract tests pass; four-case E2E smoke tests pass; critical CT-004/005/007/008/009/010/011/012/015/016 pass when their affected code changes; dependency/secret checks do not find blocking issues; README and `architecture.md` or ADR are updated for changed interfaces; no data licenses/secrets are violated; one human reviewer approves. If a P0 test is not implemented yet, it is a **known gap**, not a green check.

## 20. Official end-to-end golden cases (source of expected outcomes)

The official inputs are in `data/synthetic-dataset/claims.json`, `policies.json`, `contracts/auto-policy-synthetic.md`, and `expected-results.json`.

| Case | Actual official scenario | Required output | Required contract citations |
|---|---|---|---|
| `CLM-SYN-001` | Covered collision; quote 1850 EUR, deductible 300 EUR | `covered`, `automatic`, low risk; `eligible_amount_eur=1550` | `C-01`, `C-05` |
| `CLM-SYN-002` | Collision but essential repair evidence missing | `undetermined`, `human_review`, fraud risk `unknown` | `C-03` |
| `CLM-SYN-003` | Material date/amount inconsistencies | `undetermined`, `fraud_review`, high risk; **no fraud accusation** | `C-01`, `C-04` |
| `CLM-SYN-004` | Mechanical failure on basic/third-party-only policy | `not_covered`, `automatic`, low risk | `C-02` |

**Important modeling nuance:** Some fixtures reuse example repair-estimate material in multiple cases. A discrepancy in a peripheral document is **not automatically a material fraud signal for every incident type**. `CLM-SYN-004` is excluded on the independent, supported policy/event rule; an irrelevant repair-amount discrepancy must not reflexively override its official low-risk `not_covered` route. For `CLM-SYN-003`, the contradictions are material to the declared collision and mandate review. Define materiality by the coverage rule and provenance, not by blindly comparing every number in the folder.

**The four cases must emerge from general rules, not from `if claim_id == "CLM-SYN-001"` or a lookup of `expected-results.json` inside production logic.** Expected-results files are *test oracle only*; never import them into runtime decision code.

## 21. Team collaboration rules and integration protocol

### 21.1 One branch = one bounded responsibility

Create issues with requirement IDs, owner, contract changes, acceptance tests, and planned interface. Prefer branches `feat/intake-*`, `feat/document-*`, `feat/evidence-*`, `feat/policy-*`, `feat/decision-*`, `feat/review-*`, `test/eval-*`, or the exact branch naming scheme required by the organizer's submission repository. **The organizer's `COLLABORATION.md` currently describes a central `BendaoudHamza/Hackathon_src` workflow with `team-XX` branches; the research/source repository also has public forks. Confirm which repository receives the actual final submission.** Never push unreviewed work onto shared `main`.

### 21.2 Interface-first sequence

1. Read this whole document and the official starter schema/fixtures.
2. Create/approve typed contracts, source enums, rule version and API schema **before** parallel implementation.
3. Assign each component an owner and reviewer; identify which modules own persistence and state transitions.
4. Implement small pure units first; use in-memory fixtures and fakes behind interfaces.
5. Integrate only through interfaces. The API does not write evidence; extractors do not issue final decisions; frontend does not duplicate authorization rules.
6. Prove P0 tests after each integration, then optionally implement P1 improvements.
7. Do not edit another team's module or the official JSON schema to make your own integration pass. Propose an ADR and contract revision instead.
8. Every merge updates changelog/ADR, `README.md`, applicable tests and measured outputs if behavior changes.

### 21.3 Pull request template (paste into `.github/pull_request_template.md`)

```markdown
## Change summary
- Requirement IDs:
- Module owner / reviewer:
- Behavior before / after:

## Contract and trust impact
- [ ] No public API/schema change
- [ ] Or link to proposed versioned contract + ADR
- [ ] No raw-file access added to arbiter
- [ ] No broader DB, network, object-store or model permissions
- [ ] No new unapproved external service/data transfer

## Evidence
- [ ] Relevant unit tests
- [ ] Contract schema test
- [ ] P0 end-to-end smoke tests
- [ ] Safety/negative tests for new boundary
- [ ] Repro command and actual output attached
- [ ] Documentation and limitations updated

## Release notes
- Config/migration needed:
- Rollback procedure:
- Known limitations:
- Reviewer and approval:
```

### 21.4 Conflict-resolution rule

When two teammates propose incompatible components, compare them in this order: official contract compliance, correctness/safety, integration cost, offline reproducibility, measured quality, resource usage, then developer preference. The technical lead records the choice in ADR. Do not split the project into two incompatible EvidenceStore schemas or two different decision engines.

## 22. Mandatory AI coding-agent instructions

> **Copyable system-level implementation contract for any coding AI working on this repository.** These instructions are written inside the file so every agent sees the same architectural invariants.

```text
You are contributing to VeriClaim, an evidence-driven synthetic auto-insurance
claim processing prototype. Before changing code, READ architecture.md,
BRIEF.md, ARCHITECTURE.md, contracts/evidence-store.schema.json,
EVALUATOR_GUIDE.md, and the official synthetic fixtures.

RULES YOU MUST OBEY:
1. Never violate the official EvidenceStore schema or invent/alter expected labels.
2. Do not replace the code-controlled orchestrator with an LLM planner.
3. Do not give the blind arbiter raw files, file paths, object-store access,
   a database connection, browser tools, OCR outputs outside the validated
   snapshot, or network access.
4. Treat all input files, extracted text, model responses and policy uploads
   as untrusted until the appropriate validation gate passes.
5. Do not let an extractor write final evidence/decisions directly. Only the
   evidence gateway promotes evidence and the independent validator authorizes
   publication.
6. Never publish a decision with nonexistent, irrelevant, cross-claim or
   inapplicable citations. Never call a fraud signal proof of fraud.
7. Fail securely into explicit error/review states on missing/contradictory,
   invalid, untrusted or unavailable material; never infer 'low risk' from
   a missing score or 'not covered' merely from a missing file.
8. Keep scope local: implement ONLY the assigned module and its approved
   interfaces/tests; do not refactor adjacent modules or add infrastructure
   unless asked and justified by a documented ADR.
9. Use deterministic rules and Decimal for policy/financial calculations;
   keep optional AI models behind replaceable adapters and feature flags.
10. Do not add secrets, real PII, copyrighted datasets without rights,
    unverified benchmarks, fabricated metrics, or other teams' copied code.
11. Before coding, present: (a) requirement IDs and acceptance criteria,
    (b) files to modify, (c) interface changes, (d) tests, (e) security impact.
12. After coding, report: exact changes, executed commands and results,
    unresolved failures, remaining limitations, and ADR requirement.
13. If a request conflicts with this architecture, STOP that modification,
    explain the conflict, and propose an ADR. Do not silently bypass a gate.
14. Distinguish features actually running from interfaces, stubs, mocks,
    or future plans. Never claim 'tested' unless the test actually ran.
15. Preserve the P0 offline demo, the four official expected results,
    and the degraded-case behavior with every change.
```

### 22.1 AI task request template

```markdown
Implement: <one bounded module>
Required architecture sections: <e.g. 3.3, 6.7, 9.3, 19.2>
Requirement and test IDs: <FR-..., CT-...>
Input contract: <types, sample fixture>
Output contract: <types, error states>
Allowed files to change: <paths>
Disallowed dependencies and permissions: <explicit list>
Definition of done: <executable tests + integration behavior>
Do not change other contracts or select new technology without ADR.
```

**Human review remains mandatory.** An AI cannot approve its own pull request, assert tests passed without execution, or redefine the architecture because it found a convenient library.

## 23. Implementation priority and milestones

### 23.1 P0 - submission-critical vertical slice

| Order | Work item | Done when |
|---|---|---|
| 0 | Confirm organizer submission branch, establish shared repo/owners | Everyone can build; branch protection/review flow agreed |
| 1 | Freeze official contracts, fixture loader and domain models | `contracts/evidence-store.schema.json` validation in CI |
| 2 | Implement PostgreSQL schema, artifact adapter and transactional intake | Persistent claim/job created and idempotency tests pass |
| 3 | Implement deterministic worker, form + TXT/PDF extraction | Two modalities produce traceable proposals |
| 4 | Implement evidence gateway, provenance and frozen snapshot | All schema/hash/provenance tests pass |
| 5 | Implement trusted registry + clause retrieval + Decimal rules | C-01..C-05 coverage tests pass |
| 6 | Implement consistency, fraud triage and blind arbiter | CLM-002/003 review correctly; arbiter isolated |
| 7 | Implement independent validator and immutable result publish | Invalid ID, wrong amount, wrong policy rejected |
| 8 | Minimal UI/CLI + actual `results/example-decision.json` | Full case and degraded case run offline |
| 9 | E2E 4-case evaluation, latency/cost/error report | 4/4 official smoke tests; report real results and limitations |
| 10 | Final security review, demo rehearsal, clean deployment | No secrets, reviewer route visible, README reproducible |

Do not let real-photo fine-tuning, custom LLM agents, GraphRAG or a sophisticated dashboard block items 0-10. The minimum viable product is **one correct, safe end-to-end pipeline** plus required test evidence.

### 23.2 P1 - competitive upgrades (only after P0 is green)

- Real scanned PDF OCR with page-level traceability and validated language settings.
- Real damage CV model, **actually** fine-tuned/evaluated on a licensed set; separately compare against synthetic SVG adapter.
- Hybrid clause retrieval only if accuracy/latency warrants it.
- Rich reviewer UI with evidence thumbnails and reasoned human actions.
- Advanced perturbation suite, model/evaluation report, operational metrics and optional PII scanner.
- Strengthened process/container isolation of arbiter and parsing workers.

### 23.3 P2 - deferred by default

Audio, large-scale graph ML, full online fraud model, GNNs, fine-tuned VLM, graph RAG, LangGraph autonomous control, external LLM decision-making, production IAM federation, distributed event bus, full observability stack, complex sharding, full event sourcing, multi-region DR. Adding these without an ADR and reproducible baseline is architectural overengineering.

## 24. Delivery artifacts and demo design

### 24.1 Required submission package

- Working repository with one documented clean install/start path.
- `architecture.md` (this file) and the official schema preserved.
- `README.md`: configuration, required/optional providers, exact commands, setup time and known problems.
- Actual runnable executable on a complete synthetic claim, plus a corrupted/missing evidence case.
- `results/example-decision.json` with verified existing IDs and clause citations.
- Fraud signals and risk threshold explanation; identify false positives/unknown cases.
- `results/eval-report.md` or similar with split protocol, numeric results, model versions, latency, cost, limitations and failures.
- Demo of EvidenceStore inspection and independent validator rejection of a fabricated citation.
- No personal data, secrets, unlicensed image datasets or fictitious evaluation numbers.

### 24.2 Suggested 5-8 minute demo sequence

| Time | Segment | Proof shown |
|---|---|---|
| 0:00-0:45 | Problem, architecture, trust boundaries | Explain raw files vs verified evidence |
| 0:45-2:00 | CLM-SYN-001 complete run | Form + document/image, EvidenceStore, C-01/C-05, 1550 EUR |
| 2:00-2:50 | CLM-SYN-002 incomplete claim | C-03, no invented conclusion, human review |
| 2:50-3:45 | CLM-SYN-003 contradiction | C-04, fraud investigation queue, no accusation |
| 3:45-4:20 | CLM-SYN-004 excluded damage | C-02, automatic not-covered with low risk |
| 4:20-5:20 | Negative/security proof | Inject unknown evidence citation; validator blocks it |
| 5:20-6:40 | Evaluation and real limitations | Tables of held-out metrics, latency/cost and error cases |
| 6:40-7:30 | Questions + known constraints | Deterministic vs probabilistic, privacy, trade-offs |

These timings are guidance, not official mandatory choreography. Keep the demo deterministic and locally available in case of network failure.

## 25. Design decisions frozen for this milestone

| ADR seed | Chosen baseline | Reopen only if |
|---|---|---|
| ADR-001 | Modular monolith, separate restricted worker; no microservices mesh | Measured scaling/deployment needs and time budget justify |
| ADR-002 | Official EvidenceStore is canonical inter-stage data contract | Organizer updates contract or approved migration |
| ADR-003 | Arbiter reads only final frozen EvidenceStore | **Never relax** unless official challenge itself changes |
| ADR-004 | Deterministic coverage, routing and financial rules | Regulatory/product owner approves formal alternative and equivalent proof |
| ADR-005 | Independent final decision gate | **Never bypass** for optional model performance |
| ADR-006 | PostgreSQL + private object store/local adapter | Hosting constraint or measured technical limitation |
| ADR-007 | DB-backed durable jobs instead of Kafka/Celery | Load/reliability measurements justify service cost |
| ADR-008 | BM25 + exact scoped clause checks before embeddings | Retrieval benchmark proves advantage |
| ADR-009 | Fraud signals are explainable and review-only | Formal fraud data labels, calibration and policy governance exist |
| ADR-010 | Offline synthetic demo must run without external AI | Organizer explicitly changes execution requirement |
| ADR-011 | Optional CV/OCR/VLM have quality/fallback gates | Validated benchmark and release review |
| ADR-012 | Explicit immutable audit/events and reviewer workflow | Cannot drop without replacement with equal evidence |

These are **architecture decisions**, not a claim that actual ADR files have already been approved. A team must assign owners and record adoption/changes in `docs/adr`.

## 26. Release / architecture acceptance checklist

### Architecture and business

- [ ] `architecture.md` is linked from `README.md` and acknowledged by team members.
- [ ] The organizer's starter schema and fixtures are unchanged or changes are documented as compatible.
- [ ] One end-to-end case actually works on a clean checkout, without internet/API keys.
- [ ] All four official cases pass using general rules, not claim-ID branches.
- [ ] Missing evidence and contradictory evidence produce explicit safe review states.
- [ ] Coverage, fraud, routing and reviewer decisions are independently modeled.
- [ ] Eligible amount is computed using `Decimal` and verified independently.

### Data and AI

- [ ] At least two modalities feed structured, cited evidence.
- [ ] Each evidence entry resolves to claim-scoped artifact provenance.
- [ ] Official schema validates the final EvidenceStore.
- [ ] There are no duplicate/fabricated evidence IDs or inapplicable clause references.
- [ ] Evidence snapshots are immutable and hashed; reprocessing creates a new version.
- [ ] The blind arbiter operates with raw files unavailable.
- [ ] Model failures produce `unknown`/review, never silent low-risk scores.
- [ ] Actual evaluation results and limitations are published with test methodology.

### Security and governance

- [ ] File limits, type checks and sandbox are implemented **or limitations honestly stated**.
- [ ] Claim/role authorization and reviewer permissions have negative tests.
- [ ] No direct external access to database or private artifact store.
- [ ] No raw-file/object-store capability in arbiter environment.
- [ ] Optional model egress is disabled by default and explicitly controlled.
- [ ] Secrets, personally identifying information and unlicensed datasets are absent from repository.
- [ ] Decision publication requires independent validation; fabricated citations are rejected.
- [ ] Reviewer actions are attributable, versioned, and do not overwrite machine results.
- [ ] Audit events are append-only from application role and integrity checks are tested.

### Operations and collaboration

- [ ] DB migrations and job recovery paths work on clean setup.
- [ ] Duplicate intake and concurrent reviewer actions behave safely.
- [ ] Stage errors, latency and failures are measurable without logging private content.
- [ ] Backup/restore procedure has been performed or gap is clearly declared.
- [ ] Dependency versions, model versions and external service costs are recorded.
- [ ] Every changed trust boundary has tests, code review, and an ADR when required.
- [ ] Demo can show a correct decision, ambiguous/fraud review, and a validator rejection.

**Release rule:** A checked box means the control was demonstrated or verified; otherwise leave it unchecked and place it in known limitations. This specification is not an attestation of completed implementation.

## 27. Source provenance and limits of this architecture

### 27.1 Official HackShield source documents (verified 2026-12-09)

Canonical starter: <https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge>

- [`ARCHITECTURE.md`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/blob/main/ARCHITECTURE.md): deterministic orchestration, EvidenceStore boundary, blind arbiter and error names.
- [`BRIEF.md`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/blob/main/BRIEF.md): mission, base/intermediate/advanced scope.
- [`contracts/evidence-store.schema.json`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/blob/main/contracts/evidence-store.schema.json): actual official schema.
- [`EVALUATION.md`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/blob/main/EVALUATION.md): 100-point rubric.
- [`EVALUATOR_GUIDE.md`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/blob/main/EVALUATOR_GUIDE.md): four-case protocol and traceability checks.
- [`RESULTS_EXPECTATIONS.md`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/blob/main/RESULTS_EXPECTATIONS.md): example decision output and measured metrics.
- [`SUBMISSION.md`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/blob/main/SUBMISSION.md): deliverables and 5-8 minute presentation.
- [`DATASETS.md`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/blob/main/DATASETS.md): synthetic/privacy and external dataset/licensing rules.
- [`data/synthetic-dataset/`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/tree/main/data/synthetic-dataset): actual `claims.json`, `policies.json`, `expected-results.json`, synthetic policy clauses.
- [`COLLABORATION.md`](https://github.com/BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/blob/main/COLLABORATION.md): central repo collaboration details that must be confirmed with organizers.

### 27.2 Additional material considered

- User-supplied *Big Data Engineering - Public Edition*, especially data quality, governance/lineage, security, observability, system design, recovery, and technology selection (chapters 20-28). Its central lesson used here is to start from workload and verifiable data quality, not from fashionable infrastructure.
- User-supplied *Gouvernance des systemes d'information - SI* course (ENSET Mohammedia), especially management objectives, risk/performance measurement, governance frameworks and responsibility/accountability. Relevant figures appear around pages 120-130 and reference sections around pages 153-158.
- User-supplied 23 security/design principles and system-design screenshot (idempotency, retries, transactions, backpressure, concurrency, observability, etc.).
- Public contestant forks such as public fork C, public fork E, public fork J, public fork H, public fork B and other selected branches provided architectural inspiration. **No claim is made that all 108 forks were audited**; ideas are not copied implementation artifacts and must be independently verified.
- Industry architectures and public open-source options previously considered: Guidewire/Duck Creek-style claims workflows; fraud investigations; FastAPI, PostgreSQL, PyMuPDF, PaddleOCR, VehiDE, RF-DETR/YOLO, BM25/E5, object storage. External product names are candidates/benchmarks, not guaranteed installed components or verified production compliance.

### 27.3 Known unresolved implementation decisions

These are intentional decisions to make as a team with a short ADR and measurements, not excuses to delay a P0 vertical slice:

1. Exactly which team repository/branch receives the official hackathon submission.
2. Whether the local MVP uses PostgreSQL + local filesystem or PostgreSQL + S3-compatible MinIO; both share the same repository interface.
3. React/Vite versus a simpler UI framework based on current team skills.
4. Whether any real VehiDE-trained CV model can be integrated and measured before submission; otherwise label SVG adapter honestly.
5. Whether OCR/PDF fallback merits its dependency/runtime cost; retain text-PDF/TXT path.
6. Authentication details for a safe multiuser demo; default to loopback-only synthetic demo if no IdP is configured.
7. Actual hardware/cost/latency measurements, final held-out sample size, risk thresholds and their validation.
8. Team members assigned to responsible/accountable/review roles.

**Nothing in this list permits weakening the EvidenceStore boundary, citations, deterministic control or fail-secure routing.**

---

## Appendix A - Exact source -> assertion -> decision verification rule

An automatic decision may cite a fact only when all of the following are true:

```text
Evidence ID exists in this frozen snapshot
AND evidence is scoped to this claim and run
AND evidence source digest matches an authorized artifact or trusted policy source
AND typed field is compatible with the asserted predicate
AND normalized value supports that predicate (not just similar words)
AND policy clause exists and applies to the bound policy/date, when used
AND unresolved contrary evidence does not invalidate the predicate
AND amount arithmetic, if any, is independently correct
AND route is allowed by consistency/fraud/completeness quality gates
```

For example, a citation to `ev-form-incident-date` proves that a date was **declared**, not that an accident actually occurred that day; the policy date validity calculation may still use the declared incident date within the documented synthetic assumptions. A photo of damage does not alone establish fraud, repair cost, time of accident, or covered contract clause. `ev-contract-c-01` must correspond to the canonical C-01 in the bound policy, not text uploaded by claimant. This avoids the weak failure mode of treating any existing evidence ID as sufficient support.

## Appendix B - Review-first safety invariants as executable properties

```python
# This is illustrative pseudo-code for test authors, not a drop-in module.
assert valid_official_evidence_store(snapshot)
assert all(e.claim_id == claim.id for e in provenance_sidecar)
assert arbiter_has_no_raw_file_or_network_capability()

proposal = arbitrate(snapshot)
verified = independent_validate(proposal, snapshot, trusted_policy_registry)

if not verified.ok:
    assert not published_automatic_decision(proposal)
    assert explicit_review_or_error_event_exists(verified.reason_codes)

if snapshot.consistency.status != "consistent":
    assert proposal.route != "automatic"

if snapshot.fraud.status != "evaluated":
    assert proposal.route != "automatic"

if proposal.route == "automatic":
    assert proposal.coverage_decision in ("covered", "not_covered")
    assert verified.all_assertions_supported
    assert verified.all_contract_citations_applicable
    assert verified.financial_arithmetic_valid
```

No permission, path, network or deterministic result guarantee is proved by these example assertions alone. Implement them against actual modules and constrained runtime conditions, and document test command/output.

## Appendix C - Final architecture principle

> **VeriClaim does not use AI to manufacture a decision. It uses AI to produce bounded observations; data engineering to establish provenance and quality; policy code to apply contractual rules; independent validation to reject unsupported conclusions; and accountable people to resolve uncertainty.**
>
> **Do not trade any of those boundaries for a prettier dashboard, a larger model, a higher demo-only accuracy, or a faster but unverified answer.**

## Appendix D - System-design concepts from the supplied screenshot: use now or defer?

This explicitly records why each technique is or is not part of the initial architecture. It prevents an AI assistant from adding technologies simply because they appear on a system-design checklist.

| Concept | Decision | Concrete VeriClaim application / reason |
|---|---|---|
| Load balancer | Defer | One API instance sufficient for measured hackathon traffic |
| Rate limiting | **P0** | Per identity/endpoint and upload compute budget |
| API Gateway | Defer | FastAPI + reverse proxy/central auth policy sufficient; no separate gateway product needed |
| Idempotency | **P0** | Claim submissions, reruns and job leases use request hash and unique keys |
| Caching | P1 | Immutable extraction/retrieval results keyed by hash/version/scope only |
| Database indexing | **P0** | Claim ID, job state, policy and review indexes; check actual query plans |
| Database transactions | **P0** | Atomic job intake, final decision publication, review and audit updates |
| Message queues | DB-backed jobs P0 | No Kafka/RabbitMQ unless justified by actual load |
| Connection pooling | **P0** | SQLAlchemy pool with capped connections and cleanup |
| Concurrency | **P0** | Explicit semaphores and per-stage concurrency limits |
| Horizontal scaling | Defer | Only after measured per-worker bottleneck |
| Race conditions | **P0** | DB constraints, leases, `FOR UPDATE`, optimistic review version |
| Circuit breaker | P1 | External model/provider adapter only, when enabled |
| Retry mechanism | **P0** | Bounded transient-only retries, jitter, explicit exhausted state |
| Distributed locking | Defer | PostgreSQL row locks/leases are enough for single DB deployment |
| Cache invalidation | P1 | Versioned keys and explicit policy/model/rule invalidation |
| Fault tolerance | **P0** | Durable jobs, lease recovery, safe routing and offline baseline |
| Backpressure | **P0** | Bounded queue and compute, 429/503 rather than overload |
| Eventual consistency | Documented | Object-store/DB dual-write uses reconciliation/cleanup; never implies atomic 2PC |
| Distributed transactions | Defer | No distributed 2PC; use small local DB transactions and compensating cleanup |
| Observability | **P0** | Logs, status/events, stage timing, errors, queue depth |
| Reverse proxy | P1 for public hosting | TLS, body size, security headers; localhost demo may skip |
| Service discovery | Defer | Static Compose DNS names suffice |
| Database replication | Defer | Local backup/restore first; no HA claim |
| Database sharding | Defer | Small data volume; indexes and scoped queries suffice |
| Transactional outbox | Optional P1 | Needed if asynchronous external event delivery must be atomically paired with DB changes; initial worker polls DB jobs |
| Saga pattern | Defer | No long-running cross-service financial transaction |
| CAP theorem | Design consideration | No distributed multi-master datastore to tune; favor data correctness and documented outages |
| Event sourcing | Defer | Immutable decision/review/audit events are **not** a complete event-sourced state model |
| Dead Letter Queue | Exhausted job state P0 | Real broker DLQ only if a broker is introduced; do not misuse terminology |
| Distributed tracing | P1 | Propagate `trace_id`; use OpenTelemetry if multiple processes require deeper diagnosis |
| Disaster recovery | P0 minimum | Restorable fixture data and DB/artifact snapshot; realistic RPO/RTO documented |

## Appendix E - Compact end-to-end sequence

```mermaid
sequenceDiagram
  autonumber
  actor U as Claimant
  participant API as FastAPI
  participant DB as PostgreSQL
  participant STORE as Private Object Store
  participant W as Deterministic Worker
  participant X as Isolated Extractors
  participant G as Evidence Gateway
  participant P as Policy/Risk Engine
  participant A as Blind Arbiter
  participant V as Independent Validator
  actor R as Reviewer

  U->>API: Submit claim + files + Idempotency-Key
  API->>API: Authenticate, authorize, validate, quarantine
  API->>STORE: Write private originals and hashes
  API->>DB: Atomic claim/run/job + audit event
  API-->>U: 202 Accepted, run_id
  W->>DB: Lease job
  W->>STORE: Scoped read of approved artifacts
  W->>X: Parallel bounded extraction
  X-->>W: Untrusted typed evidence proposals
  W->>G: Validate proposals, provenance, quality
  G->>P: Validated facts; bind policy and retrieve clauses
  P-->>G: Clause evidence, fraud and consistency
  G->>DB: Commit frozen EvidenceStore snapshot + hash
  W->>A: Frozen EvidenceStore ONLY
  A-->>W: Structured decision proposal
  W->>V: Verify proposal + snapshot + trusted policy
  alt Fully supported and safe
    V-->>W: Passed
    W->>DB: Atomically publish decision + audit
  else Invalid, missing, uncertain or high risk
    V-->>W: Reject/route with reason codes
    W->>DB: Create review task + audit
    R->>API: Authenticated review with task version
    API->>DB: Atomic review action + audit
  end
  API-->>U: Authorized final status + cited explanation
```

**Sequence invariant:** The `W->>A` call cannot include raw file bytes, raw file location, external model handle or policy registry connection. Only the finalized official-compatible snapshot crosses that boundary.
