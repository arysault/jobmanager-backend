# ADR 0001: Core data model

- Status: Accepted
- Date: 2026-12-03

## Context

Jobs Manager tracks job applications and, later, scores a resume against each job with a deterministic score plus an optional LLM analysis. Before writing models, repositories and migrations we need a stable shape for the core tables, their constraints and who owns which write. The MVP is single user, but the schema should not need a rewrite when more users appear. Alembic must be able to generate and reverse every change cleanly.

In two sentences: everything belongs to a user and revolves around the application, so every table hangs off `users` or `applications` with cascading deletes. Constraints that protect data integrity live in the database; business rules (status history, hashing, board ordering) live in the service layer.

## Decision

### Scope

- **Phase 1 (this change):** `users`, `applications`, `application_status_history`, `resumes`.
- **Phase 2 (deferred, shape recorded only):** `match_results`, `job_profiles`. See "Phase 2 shape" below.

### Conventions

- Primary keys are UUIDs, generated in Python (`uuid.uuid4` as the column default).
- All timestamps are `timestamptz`, UTC, timezone aware.
- `created_at` on every table with `server_default=now()`.
- `updated_at` only on mutable tables: `users`, `applications`, `resumes`.
- Single-user MVP: a demo user is created by `scripts/seed.py`.

### Tables

**users**

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| email | String(320) | unique on `lower(email)` via functional unique index |
| name | String(200) | |
| created_at, updated_at | timestamptz | |

**applications**

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK -> users, ON DELETE CASCADE | |
| company | String(200) | |
| role | String(200) | |
| job_url | String(2048) | nullable |
| job_description | Text | nullable, `CHECK (char_length(job_description) <= 50000)` |
| job_hash | CHAR(64) | nullable, SHA-256 hex of the normalized job description, `CHECK (job_hash IS NULL OR job_hash ~ '^[0-9a-f]{64}$')` |
| status | VARCHAR(16) + CHECK | see below |
| board_position | INTEGER NOT NULL | order inside a kanban column |
| applied_at | timestamptz | nullable |
| source | String(50) | nullable, free text (e.g. "linkedin", "referral") |
| notes | Text | nullable, `CHECK (char_length(notes) <= 10000)` |
| created_at, updated_at | timestamptz | |

- `job_hash` is computed by the caller/service through a pure helper (normalize, then SHA-256). Neither the repository nor the database computes it. It lets phase 2 detect when a job description changed and the job profile must be rebuilt.
- `status` uses `sa.Enum(ApplicationStatus, native_enum=False, create_constraint=True, length=16)`, mapped to a Python `StrEnum` `ApplicationStatus { APPLIED, INTERVIEW, OFFER, REJECTED }`. This stores a VARCHAR with a CHECK constraint.
- `board_position`: appending a card to a column uses `max(board_position) + 1000` within `(user_id, status)`. The gap of 1000 allows inserting between cards without rewriting neighbours. No unique constraint. The board sorts by `(board_position, created_at)`. Renormalizing positions when gaps run out is a future service concern.

**application_status_history**

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| application_id | UUID FK -> applications, ON DELETE CASCADE | |
| from_status | VARCHAR(16) + CHECK | nullable (null on creation) |
| to_status | VARCHAR(16) + CHECK | |
| changed_at | timestamptz | default `clock_timestamp()`, so several changes in one transaction stay ordered |
| created_at | timestamptz | |

- Rows are written by the service layer (future `ApplicationService.create` and `ApplicationService.change_status`) in the same transaction as the application change. Not by repositories, not by a DB trigger.

**resumes**

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK -> users, ON DELETE CASCADE | |
| raw_text | Text | `CHECK (char_length(raw_text) <= 50000)` |
| content_hash | CHAR(64) | SHA-256 hex of the normalized text, `CHECK (content_hash ~ '^[0-9a-f]{64}$')` |
| is_active | Boolean | default false |
| created_at, updated_at | timestamptz | |

- Partial unique index on `(user_id) WHERE is_active` guarantees at most one active resume per user.
- Unique `(user_id, content_hash)` prevents uploading the same resume twice.
- `ResumeRepository.set_active` deactivates the user's other resumes with ORM updates and flushes, then activates the target, in the same session (order matters for the partial unique index; ORM updates keep `updated_at` fresh). It returns `None` when the resume is not owned by the user. `is_active` is not settable through `update()`.

### Deletes

- `users -> applications`, `users -> resumes`, `applications -> application_status_history`: `ON DELETE CASCADE` in the database.
- ORM relationships use `cascade="all, delete-orphan"` and `passive_deletes=True`, so SQLAlchemy relies on the database cascade instead of loading children.

### Indexes

- applications: `(user_id, status, board_position)` for the board, `(user_id, applied_at DESC)` for the list view, `(user_id, job_hash)` for duplicate/profile lookups.
- application_status_history: `(application_id, changed_at)`.
- resumes: partial unique `(user_id) WHERE is_active`, unique `(user_id, content_hash)`.
- users: unique functional index on `lower(email)`.

### Layer responsibilities

- Repositories are queries only: they expose primitives, `flush()` but never `commit()`, and translate driver errors: unique/exclusion violations (SQLSTATE 23505/23P01) -> `ConflictError` (409); check/not null/foreign key violations (23514/23502/23503) and `DataError` -> `DomainValidationError` (422); connection, interface and network errors -> `DatabaseUnavailableError` (503). Programming errors propagate unchanged.
- Ownership: repositories of user-owned tables (applications, resumes) expose only user-scoped lookups and deletes (`get_for_user`, `list_for_user`, `delete_for_user`); the history repository is append-only and checks ownership on `add`. `update()` accepts only a per-repository allowlist of columns and never `id`, `user_id`, `created_at`, `updated_at`.
- Services own transactions and business rules (history rows, hashing, board position calculation).

### Testing

- Integration tests run against the Docker Compose / CI Postgres (not testcontainers), each test wrapped in a transaction rolled back at the end.
- DB tests are skipped unless `REQUIRE_DB=1`.

### Phase 2 shape (not implemented)

- **match_results**: `application_id` FK CASCADE, `resume_id` FK CASCADE, `deterministic_score`, `llm_score`, skills, `summary`, `suggestions`, tokens, latency, cost, `model_used`, `created_at`.
- **job_profiles**: 1:1 with `applications`, `must_have`, `nice_to_have`; rebuilt when `applications.job_hash` changes.
- Open, to be decided by the matching feature ADR: skills shape (JSONB arrays vs child table), token in/out split, cost unit (e.g. micro-USD integer vs NUMERIC), and whether/where pgvector embeddings are stored.

## Consequences

Positive:

- Multi-user ready from day one at the cost of one FK per root table; single-user MVP just uses the seeded demo user.
- Integrity (length limits, one active resume, unique emails, valid statuses) is enforced by Postgres even if a bug bypasses the schema layer.
- VARCHAR + CHECK for status keeps Alembic migrations simple: adding a status is a constraint swap, not an `ALTER TYPE`.
- Status history and job hashing live in plain, unit-testable service code instead of triggers.
- Gapped `board_position` makes drag and drop a single-row update in the common case.

Negative / trade-offs:

- Service code must remember to write history rows and compute `job_hash`; this is covered by service tests rather than guaranteed by the DB.
- Without a unique constraint, `board_position` ties are possible; `created_at` breaks ties, and renormalization will eventually be needed.
- Python-side UUID generation means raw SQL inserts must supply their own ids.
- Integration tests require a running Postgres (`REQUIRE_DB=1`), so they are not hermetic like testcontainers.

API contract impact: none. This change adds models and a migration only, no schemas or routes, so `openapi.json` does not change and the web client is unaffected.

Migration: one reversible Alembic revision creating the four phase 1 tables, constraints and indexes; downgrade drops them in reverse dependency order. No existing data is affected.

## Alternatives considered

- **PostgreSQL native ENUM for status:** stricter type, but adding or renaming values needs `ALTER TYPE` outside autogenerate and cannot be cleanly downgraded. Rejected.
- **Integer / bigserial PKs:** smaller and ordered, but leak row counts in URLs and complicate client-side ids. Rejected in favour of UUIDv4.
- **DB trigger for status history:** guarantees a row on every change, but hides logic from Python, is harder to test and to evolve. Rejected.
- **Computing `job_hash` in a generated column or the repository:** normalization rules are a business concern that may change; a pure helper keeps them testable and versionable. Rejected.
- **Fractional / lexorank board positions:** no renormalization ever, but more complex for an MVP. Integer with gaps is enough for now.
- **No users table in the single-user MVP:** simpler today, but a breaking migration later. Rejected.
- **testcontainers for integration tests:** hermetic, but slower and needs Docker inside CI jobs; the compose/CI Postgres service is already available. Rejected for now.
