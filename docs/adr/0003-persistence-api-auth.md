# ADR-0003: Persistence, API, authentication and review (M2)

Status: accepted (M2, 2026-12-10). Implements the [design specification V6.1](../architecture/design-specification-v6.1.md) FR-09, FR-13, CT-015..018, CT-024.

## Context
M1 ran the pipeline in memory from a CLI. M2 adds durable storage, an HTTP API, users with roles, a human review
queue and a persistent audit trail. The M1 guarantees (blind arbiter, independent validator, frozen snapshot,
ADR-0002) must hold unchanged, and the M1 CLI must keep working.

## Decisions

1. **PostgreSQL 16 in Docker (dev), SQLAlchemy 2 + Alembic, psycopg 3.** One migration (`0001`). `alembic check`
   is part of the tests, so models and migration cannot drift.
2. **Immutability in the database, not only in code.** `evidence_snapshots`, `automated_decisions`,
   `review_actions` and `audit_events` have triggers that reject UPDATE, DELETE and TRUNCATE. A human decision is
   always a new `review_actions` row. The *effective* decision is computed at read time: the latest final human
   action, else the latest automated decision.
3. **Audit log is a global hash chain.** Each event stores `prev_hash` and
   `event_hash = sha256(prev_hash || canonical(event))`. Appends are serialized with `pg_advisory_xact_lock`.
   `GET /audit/verify` recomputes the chain. Audit payloads hold IDs, codes and hashes, never raw document text.
4. **Durable jobs, not a broker.** `processing_jobs` is leased with `FOR UPDATE SKIP LOCKED`. A heartbeat extends
   the lease. Every write is fenced by `lease_owner` + `version`, so a worker whose lease expired cannot commit.
   Retries are bounded (`MAX_JOB_ATTEMPTS`, backoff `2,10,30`s). An exhausted job is dead-lettered with a
   `technical_failure` automated decision **and** a human review task, so it never ends silently. Persisting a
   result (snapshot, decision, review task, run, job status, claim status, audit events) is one transaction.
5. **Raw files live in a content-checked object store** (`var/object-store`, mode 0600, opaque keys
   `CLM-…/art-<16 hex>`). Every read re-checks the sha256 recorded at intake (`artifact_integrity` on mismatch).
   The arbiter still receives only the canonical snapshot bytes, never raw documents or the database.
6. **Authentication** adapted from a public fork of the starter ([THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md); scrypt, dummy hash against user enumeration by timing, lockout),
   upgraded to opaque bearer tokens stored as SHA-256 digests with expiry and revocation. No JWT: tokens must be
   revocable, and the API is the only verifier.
7. **Authorization is one function** (`claim_access`) used by every claim route. It returns 404 rather than 403,
   so claim IDs cannot be probed. Queue rights come from `QUEUE_ROLES`. Owners cannot review their own claims.
   Submitters get a reduced decision view (no fraud score or signals).
8. **Idempotency** is keyed per user, with a SHA-256 fingerprint of the canonical request. A concurrent duplicate
   resolves through the unique constraint (IntegrityError → replay).

## Consequences
- Rate limiting is in-process: correct for one API replica only.
- The dev database user owns the schema and could drop the triggers. Production needs a separate, non-owner
  runtime role (see known-limitations).
- An object written before a failed commit stays on disk as an unreferenced orphan (harmless, not yet collected).
