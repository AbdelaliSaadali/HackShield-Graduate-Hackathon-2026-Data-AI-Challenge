# VeriClaim API

Machine-readable contract: [`docs/api/openapi.json`](api/openapi.json) (regenerate with `make openapi`).
Interactive docs: run `make api` and open `http://127.0.0.1:8000/docs`.

## Conventions

- **Auth:** `POST /auth/token` returns an opaque bearer token (`Authorization: Bearer <token>`). Only a SHA-256
  digest of the token is stored. Tokens expire after `TOKEN_TTL_MINUTES` (60) and can be revoked (`/auth/logout`).
- **Errors** always have the shape `{"error": {"code": "...", "message": "...", "request_id": "..."}}`.
  They never echo the input. Validation errors list field paths only.
- **Unauthorized claim access returns 404 `not_found`**, the same as a claim that does not exist, so claim IDs
  cannot be probed.
- **Optimistic concurrency:** review mutations carry `expected_version`; a stale version returns 409 `version_conflict`.
- **Idempotency:** `POST /claims` requires `Idempotency-Key` (`^[A-Za-z0-9._:-]{8,80}$`), unique per user. A replay
  of the same request returns the original result with `Idempotent-Replayed: true` (status 200). The same key with
  a different body returns 409 `idempotency_key_reused`.
- **Limits:** request body ≤ `MAX_CLAIM_UPLOAD_MIB` (413 `payload_too_large`, counted while streaming); 60
  requests/min per user and 10 logins/min per client and username (429 `rate_limited`); 5 failed logins lock the
  account for 15 min (429 `account_locked`).
- **Security headers** on every response: `X-Content-Type-Options`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, a restrictive CSP and `X-Request-ID`.

## Roles

| Role | Can do |
|---|---|
| `submitter` | submit claims; see **own** claims and a reduced decision view (no fraud score, signals or reviewer notes, so the claimant is not tipped off) |
| `reviewer` | `human_review` queue; claims that have a task in that queue: full decision, history, evidence |
| `investigator` | `fraud_review` queue; same rights on claims with a task in that queue |
| `auditor` | read every claim, history, evidence and audit trail; verify the audit chain; **cannot decide** |
| `admin` | everything, including creating users |

Segregation of duties: nobody can claim or decide a review task on a claim they own (403 `own_claim`).

## Endpoints

| Method + path | Roles | Purpose | Main statuses |
|---|---|---|---|
| `GET /health` | public | liveness | 200 |
| `GET /ready` | public | database reachable | 200, 503 |
| `POST /auth/token` | public | `{username, password}` → `{access_token, token_type, expires_at, role}` | 200, 401 `invalid_credentials`, 429 |
| `POST /auth/logout` | any | revoke the current token | 204 |
| `GET /me` | any | `{user_id, username, role}` | 200 |
| `POST /admin/users` | admin | `{username, password (≥12 chars), role}` | 201, 409 `username_taken`, 422 `weak_password` |
| `POST /claims` | submitter, admin | multipart: `claim` (form JSON, official claim schema) + `attachments` (files) | 202 `{claim_id, submission_id, job_id, status}`, 200 replay, 409, 413, 422 `invalid_submission` |
| `GET /claims` | any | claims visible to the caller | 200 |
| `GET /claims/{id}` | access rule | status, job state, artifact list (opaque storage names) | 200, 404 |
| `GET /claims/{id}/decision` | access rule | **effective** decision: latest human final decision, else latest automated one; submitters get the reduced view | 200, 404, 409 `not_decided` |
| `GET /claims/{id}/history` | staff + access rule | every automated decision and every reviewer action, in order | 200, 404 |
| `GET /claims/{id}/evidence` | staff + access rule | frozen EvidenceStore snapshot (official schema) + sha256 | 200, 404 |
| `GET /claims/{id}/evidence-graph` | staff + access rule | evidence graph of the latest automated decision (decision → rule → evidence/clause → source), built from stored records only; `?format=json\|dot\|markdown` | 200, 404 |
| `GET /claims/{id}/audit` | auditor, admin | audit events for the claim + global chain check | 200, 404 |
| `GET /audit/verify` | auditor, admin | `{chain_ok, events_checked, first_bad_event_id}` | 200 |
| `GET /review/tasks` | reviewer, investigator, admin | open/claimed tasks in the caller's queues | 200 |
| `POST /review/tasks/{id}/claim` | queue role | `{expected_version}` → task assigned to caller | 200, 403, 404, 409 |
| `POST /review/tasks/{id}/release` | assignee, admin | `{expected_version, reason?}` | 200, 403, 409 |
| `POST /review/tasks/{id}/decision` | assignee | see below | 200, 403, 409, 422 |

**Access rule** (`api/deps.py::claim_access`, used by every claim route): admin and auditor see every claim; the
owner sees their own; reviewers and investigators see claims that have a task in one of their queues. Anything
else returns 404.

### Reviewer decision

```json
{"expected_version": 3, "action": "override", "final_disposition": "covered",
 "eligible_amount_eur": "1550.00", "reason": "Estimate verified with the garage by phone.",
 "cited_evidence_ids": ["ev-doc-repair-amount-total"]}
```

- `action`: `confirm` | `override` | `request_information`.
- `confirm` only applies to automated `covered` / `not_covered` recommendations. An `undetermined` result must be
  overridden with an explicit outcome.
- `override` needs a reason of at least 20 characters (also enforced by a DB CHECK) and a final disposition. A
  `covered` override also needs an amount.
- Final actions must cite at least one evidence ID, and every cited ID must exist in the claim's frozen snapshot
  (422 `citation_invalid`).
- `request_information` keeps the task open and sets the claim to `information_requested`.
- The reviewer's decision is a **new row** in `review_actions`. The automated decision row is append-only at the
  database level and is never changed.

### Example session

```bash
TOKEN=$(curl -s -X POST localhost:8000/auth/token -H 'content-type: application/json' \
  -d '{"username":"demo-submitter","password":"…"}' | jq -r .access_token)
curl -s -X POST localhost:8000/claims -H "Authorization: Bearer $TOKEN" -H 'Idempotency-Key: demo-0001' \
  --form-string "claim=$(cat claim.json)" -F attachments=@repair-estimate.txt -F attachments=@damage-left-side.svg
make worker      # or: .venv/bin/python -m app.worker --once
curl -s localhost:8000/claims/CLM-SYN-001/decision -H "Authorization: Bearer $TOKEN"
```
