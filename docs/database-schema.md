# Database schema (PostgreSQL 16, migration `0001_initial_schema`)

Generated from `backend/app/storage/models.py` (`alembic check` confirms the migration matches it). 
Append-only tables reject UPDATE, DELETE and TRUNCATE through triggers that call `vericlaim_forbid_mutation()`:
`audit_events`, `automated_decisions`, `evidence_snapshots`, `review_actions`.

## `audit_events` (append-only)

| Column | Type | Null | Key / default |
|---|---|---|---|
| `seq` | BIGINT | no | PK |
| `event_id` | VARCHAR(40) | no |  |
| `occurred_at` | DATETIME | no |  |
| `claim_id` | VARCHAR(48) | yes |  |
| `run_id` | VARCHAR(60) | yes |  |
| `actor` | VARCHAR(80) | no |  |
| `stage` | VARCHAR(40) | no |  |
| `action` | VARCHAR(60) | no |  |
| `status` | VARCHAR(32) | no |  |
| `payload` | JSONB | no |  |
| `payload_digest` | VARCHAR(64) | no |  |
| `prev_hash` | VARCHAR(64) | no |  |
| `event_hash` | VARCHAR(64) | no |  |

- UNIQUE `None` (event_hash)
- UNIQUE `None` (event_id)
- INDEX `ix_audit_events_claim_id` (claim_id)

## `users`

| Column | Type | Null | Key / default |
|---|---|---|---|
| `user_id` | VARCHAR(40) | no | PK |
| `username` | VARCHAR(48) | no |  |
| `role` | VARCHAR(16) | no |  |
| `password_hash` | VARCHAR(200) | no |  |
| `active` | BOOLEAN | no | server default |
| `failed_logins` | INTEGER | no | server default |
| `locked_until` | DATETIME | yes |  |
| `created_at` | DATETIME | no | server default |

- UNIQUE `None` (username)
- CHECK `ck_users_role`: `role IN ('submitter', 'reviewer', 'investigator', 'auditor', 'admin')`

## `api_tokens`

| Column | Type | Null | Key / default |
|---|---|---|---|
| `token_digest` | VARCHAR(64) | no | PK |
| `user_id` | VARCHAR(40) | no | FK → `users.user_id` |
| `expires_at` | DATETIME | no |  |
| `revoked_at` | DATETIME | yes |  |
| `created_at` | DATETIME | no | server default |

- INDEX `ix_api_tokens_user_id` (user_id)

## `claims`

| Column | Type | Null | Key / default |
|---|---|---|---|
| `claim_id` | VARCHAR(48) | no | PK |
| `owner_user_id` | VARCHAR(40) | no | FK → `users.user_id` |
| `policy_id_declared` | VARCHAR(48) | no |  |
| `status` | VARCHAR(24) | no |  |
| `version` | INTEGER | no | server default |
| `created_at` | DATETIME | no | server default |
| `updated_at` | DATETIME | no | server default |

- CHECK `ck_claims_status`: `status IN ('received', 'processing', 'completed', 'needs_human_review', 'invalid_input', 'failed', 'resolved')`
- INDEX `ix_claims_owner_user_id` (owner_user_id)

## `submissions`

| Column | Type | Null | Key / default |
|---|---|---|---|
| `submission_id` | VARCHAR(40) | no | PK |
| `claim_id` | VARCHAR(48) | no | FK → `claims.claim_id` |
| `submitted_by` | VARCHAR(40) | no | FK → `users.user_id` |
| `idempotency_key` | VARCHAR(80) | no |  |
| `request_sha256` | VARCHAR(64) | no |  |
| `created_at` | DATETIME | no | server default |

- UNIQUE `uq_submissions_idem` (submitted_by, idempotency_key)
- INDEX `ix_submissions_claim_id` (claim_id)

## `artifacts`

| Column | Type | Null | Key / default |
|---|---|---|---|
| `artifact_id` | VARCHAR(40) | no | PK |
| `claim_id` | VARCHAR(48) | no | FK → `claims.claim_id` |
| `submission_id` | VARCHAR(40) | no | FK → `submissions.submission_id` |
| `role` | VARCHAR(24) | no |  |
| `media_type` | VARCHAR(64) | no |  |
| `sha256` | VARCHAR(64) | no |  |
| `byte_count` | BIGINT | no |  |
| `storage_key` | VARCHAR(200) | no |  |
| `declared_name` | VARCHAR(120) | yes |  |
| `created_at` | DATETIME | no | server default |

- INDEX `ix_artifacts_claim_id` (claim_id)

## `processing_jobs`

| Column | Type | Null | Key / default |
|---|---|---|---|
| `job_id` | VARCHAR(40) | no | PK |
| `claim_id` | VARCHAR(48) | no | FK → `claims.claim_id` |
| `submission_id` | VARCHAR(40) | no | FK → `submissions.submission_id` |
| `status` | VARCHAR(16) | no |  |
| `attempts` | INTEGER | no | server default |
| `max_attempts` | INTEGER | no |  |
| `available_at` | DATETIME | no | server default |
| `lease_owner` | VARCHAR(80) | yes |  |
| `lease_expires_at` | DATETIME | yes |  |
| `last_error_code` | VARCHAR(40) | yes |  |
| `version` | INTEGER | no | server default |
| `created_at` | DATETIME | no | server default |
| `updated_at` | DATETIME | no | server default |

- CHECK `ck_jobs_status`: `status IN ('queued', 'running', 'succeeded', 'retry_wait', 'dead')`
- CHECK `ck_jobs_attempts`: `attempts >= 0 AND attempts <= max_attempts`
- UNIQUE INDEX `uq_jobs_active_claim` (claim_id) WHERE `status IN ('queued', 'running', 'retry_wait')`
- INDEX `ix_jobs_ready` (status, available_at)

## `runs`

| Column | Type | Null | Key / default |
|---|---|---|---|
| `run_id` | VARCHAR(60) | no | PK |
| `job_id` | VARCHAR(40) | no | FK → `processing_jobs.job_id` |
| `claim_id` | VARCHAR(48) | no | FK → `claims.claim_id` |
| `attempt` | INTEGER | no |  |
| `status` | VARCHAR(24) | no |  |
| `pipeline_version` | VARCHAR(40) | no |  |
| `stages` | JSONB | no | server default |
| `errors` | JSONB | no | server default |
| `started_at` | DATETIME | no | server default |
| `finished_at` | DATETIME | yes |  |

- INDEX `ix_runs_job_id` (job_id)
- INDEX `ix_runs_claim_id` (claim_id)

## `evidence_snapshots` (append-only)

| Column | Type | Null | Key / default |
|---|---|---|---|
| `snapshot_id` | VARCHAR(60) | no | PK |
| `run_id` | VARCHAR(60) | no | FK → `runs.run_id` |
| `claim_id` | VARCHAR(48) | no | FK → `claims.claim_id` |
| `schema_version` | VARCHAR(40) | no |  |
| `sha256` | VARCHAR(64) | no |  |
| `canonical` | BLOB | no |  |
| `provenance` | JSONB | no |  |
| `frozen_at` | DATETIME | no |  |
| `created_at` | DATETIME | no | server default |

- UNIQUE `None` (run_id)
- INDEX `ix_evidence_snapshots_claim_id` (claim_id)

## `automated_decisions` (append-only)

| Column | Type | Null | Key / default |
|---|---|---|---|
| `decision_id` | VARCHAR(40) | no | PK |
| `run_id` | VARCHAR(60) | no | FK → `runs.run_id` |
| `claim_id` | VARCHAR(48) | no | FK → `claims.claim_id` |
| `snapshot_id` | VARCHAR(60) | yes | FK → `evidence_snapshots.snapshot_id` |
| `status` | VARCHAR(32) | no |  |
| `disposition` | VARCHAR(16) | yes |  |
| `route` | VARCHAR(16) | yes |  |
| `fraud_risk` | VARCHAR(16) | yes |  |
| `eligible_amount_eur` | NUMERIC(12, 2) | yes |  |
| `validator_status` | VARCHAR(16) | no |  |
| `payload` | JSONB | no |  |
| `created_at` | DATETIME | no | server default |

- UNIQUE `None` (run_id)
- INDEX `ix_automated_decisions_claim_id` (claim_id)

## `review_tasks`

| Column | Type | Null | Key / default |
|---|---|---|---|
| `task_id` | VARCHAR(40) | no | PK |
| `claim_id` | VARCHAR(48) | no | FK → `claims.claim_id` |
| `decision_id` | VARCHAR(40) | no | FK → `automated_decisions.decision_id` |
| `queue` | VARCHAR(16) | no |  |
| `status` | VARCHAR(16) | no |  |
| `reason_codes` | JSONB | no |  |
| `assigned_to` | VARCHAR(40) | yes | FK → `users.user_id` |
| `version` | INTEGER | no | server default |
| `created_at` | DATETIME | no | server default |
| `updated_at` | DATETIME | no | server default |

- CHECK `ck_tasks_status`: `status IN ('open', 'claimed', 'resolved')`
- CHECK `ck_tasks_queue`: `queue IN ('human_review', 'fraud_review')`
- INDEX `ix_review_tasks_claim_id` (claim_id)
- INDEX `ix_tasks_queue_status` (queue, status)
- UNIQUE INDEX `uq_tasks_open_per_decision` (decision_id) WHERE `status <> 'resolved'`

## `review_actions` (append-only)

| Column | Type | Null | Key / default |
|---|---|---|---|
| `action_id` | VARCHAR(40) | no | PK |
| `task_id` | VARCHAR(40) | no | FK → `review_tasks.task_id` |
| `claim_id` | VARCHAR(48) | no | FK → `claims.claim_id` |
| `decision_id` | VARCHAR(40) | no | FK → `automated_decisions.decision_id` |
| `actor_user_id` | VARCHAR(40) | no | FK → `users.user_id` |
| `action` | VARCHAR(24) | no |  |
| `final_disposition` | VARCHAR(16) | yes |  |
| `eligible_amount_eur` | NUMERIC(12, 2) | yes |  |
| `reason` | TEXT | no | server default |
| `cited_evidence_ids` | JSONB | no | server default |
| `cited_clause_ids` | JSONB | no | server default |
| `task_version` | INTEGER | no |  |
| `created_at` | DATETIME | no | server default |

- CHECK `ck_actions_override_reason`: `action <> 'override' OR char_length(reason) >= 20`
- CHECK `ck_actions_action`: `action IN ('claim', 'release', 'confirm', 'override', 'request_information')`
- INDEX `ix_review_actions_task_id` (task_id)
- INDEX `ix_review_actions_claim_id` (claim_id)

