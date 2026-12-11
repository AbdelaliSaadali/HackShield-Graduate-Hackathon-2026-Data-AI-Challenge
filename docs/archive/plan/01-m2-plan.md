# M2 plan: third modality, persistence, API and review (historical)

> **Historical document (superseded).** This plan was written during development on 9–10 December 2026 and is kept for
> traceability only. Names of other hackathon teams are replaced by neutral labels ("public fork A", …). Its status lines describe the project at that time, not the final state. Current status:
> [docs/progress.md](../../progress.md). References to `architecture.md` now point to
> [docs/architecture/design-specification-v6.1.md](../../architecture/design-specification-v6.1.md).

Original status (9 December 2026): draft for team review. Outcome: M2a and M2b were implemented and tested (checkpoint
`6fa7608`); M2c, the sealed held-out evaluation set (B-15), was not built.
Source of truth remains `architecture.md` V6.1. M1 contracts (proposal → gateway → snapshot → arbiter →
validator) do not change; M2 adds around them.

## 1. Goal
1. **M2a (offline, no new heavy dependencies):** the SVG image extractor (B-11) as a third modality, plus the
   image-vs-declaration consistency rules. Official cases must keep their expected outcomes.
2. **M2b (needs Docker):** PostgreSQL persistence with transactional intake, durable jobs, the FastAPI API with
   demo auth/RBAC, and the review service with a persisted audit chain (B-12, B-13, B-14).
3. **M2c:** a held-out synthetic evaluation set sealed **before** any tuning, and `make eval` (B-15).

Out of scope for M2: real-photo CV (YOLO/RF-DETR on VehiDE, P1, architecture §506/§565), audio, reviewer UI
(B-17), any external LLM. Nothing is pushed until the team confirms the submission repo and branch.

## 2. Work packages

| ID | Package | Owner | Main deliverables | Acceptance (tests) | Size |
|---|---|---|---|---|---|
| B-11 | SVG damage adapter | C | `extractors/vision.py` (adapting public fork A's SVG handling, with permission): defusedxml parse, element allowlist, **`<title>`, `<desc>`, `<text>`, `aria-*` ignored** (reading them would be cheating), geometry-only analysis of damage-coloured shapes against the vehicle outline → zones, side, region count, `image_region` refs; runs in the existing isolated worker (30 s, 1 per claim) | image tests from §568: corrupt, tiny, blank, duplicate, clean vehicle, damage fixture, contradicting location, extractor unavailable; title/desc changed but drawing same ⇒ same facts | M |
| B-11b | Image consistency rules | B | `DAMAGE_DESCRIPTION_CONFLICT` (observed vs declared zone), `NO_VISIBLE_DAMAGE` as a **reliability** finding (see D-1); extend `PATH_INPUTS` with image facts | generalization tests extended; four official cases unchanged | S |
| B-12 | Storage + intake + jobs | A | SQLAlchemy + Alembic schema (claims, runs, artifacts, evidence, snapshots, decisions, review tasks, audit events); idempotency key on intake; job lease with heartbeat; private local object store | CT-016 (idempotency), CT-017 (concurrent run/version conflict), CT-024 (restart resumes job), migration up/down | L |
| B-13 | API + auth | A/E | FastAPI: submit claim, get status/decision/evidence, review endpoints; demo tokens with roles (submitter, reviewer, auditor); claim scoping; safe error bodies; size and rate limits | CT-015 (authz denied, no cross-claim reads), CT-018 (reviewer actions audited), error bodies leak no paths/stack traces | L |
| B-14 | Review + audit | A | Versioned review tasks, append-only actions (approve / override with reason / request info), audit chain persisted and verifiable from DB | audit tamper test on stored rows; override requires reason and cites evidence | M |
| B-15 | Evaluation | E | Generator for a held-out set (seeded, sealed hash committed before tuning), perturbations (OCR noise, paraphrase, missing docs, injected text), `make eval` report: per-route accuracy with CIs, citation validity, latency p50/p95 | report reproducible from seed; no thresholds tuned after the seal | M |
| B-16 | Security/release (rest) | E | dependency audit, backup + restore drill, licences list, README run-book | CT-025, CT-026 in CI | S |

Order: B-11 → B-11b (offline, can start immediately after review) ‖ B-12 → B-13/B-14 (Docker) → B-15 → B-16.
B-15's generator can be written in parallel, but the set is sealed before B-11b thresholds are finalised.

## 3. Decisions needed before starting

| ID | Decision | Why it matters | Proposal |
|---|---|---|---|
| D-1 | **What does "image shows no visible damage" mean?** CLM-SYN-002 declares a front impact; its only attachment is a front-bumper drawing with no damage. Expected: `undetermined / human_review / unknown / C-03`. If "no visible damage" were a *material contradiction*, precedence step 2 would send it to `fraud_review` and break the official expectation. | Changes how ADR-0002 treats image evidence | Treat absence of visible damage as a **reliability** finding (ambiguous ⇒ human review), never as proof of fraud: a drawing or photo can miss damage. Record it in an ADR-0002 amendment. A *positive* mismatch (damage clearly seen on a different zone) stays a material contradiction. |
| D-2 | Reuse of public fork A's SVG/CV code | Owners granted permission to reuse | Adapt their defusedxml SVG sanitizer and damage-region analysis for B-11 (attribution header, our own tests). Use the drawing-geometry path only, no OpenCV/resvg wheels in M2a, unless the team accepts the extra dependencies |
| D-3 | Submission repo/branch (B-01) | Needed before any push | Team confirms; then add remote |
| D-4 | Docker Desktop available on the dev machine (B-05) | Required for B-12..B-14 | Start Docker; Postgres 16 image (~400 MB disk) |
| D-5 | API framework extras | Disk/deps | Install `.[api]` only (FastAPI, uvicorn, SQLAlchemy, Alembic, psycopg) — still no ML libraries |
| D-6 | Owners A–E real names (B-07) | Progress tracking | Fill in `docs/progress.md` |

## 4. Risks
- **Image rule over-reach:** any new image finding can change official outcomes through precedence; every B-11b
  rule ships with the four golden tests and generalization tests in the same change.
- **SVG adapter is fixture-specific by nature:** it reads drawings, not photos. Documented as such; it never
  claims real CV performance (architecture §506).
- **DB introduces new failure modes** (partial writes, lost leases). Mitigated by transactional stage commits and
  CT-016/017/024; the offline CLI path stays as a regression harness.
- **Scope:** B-12..B-14 are large. If time is short, deliver B-12 + minimal B-13 (submit/status/decision) first and
  keep the review service JSON-only, as in M1.

## 5. Disk budget
M2a: no new dependencies. M2b: `.[api]` ≈ +40 MB in `.venv`, Postgres image ≈ 400 MB (outside the repo).
No models or datasets are downloaded in M2.
