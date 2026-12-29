# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Breaking API changes are marked **Breaking** in their entry. Until 1.0.0, a minor version may contain breaking changes.

## [Unreleased]

### Added

- Project bootstrap:
  - FastAPI application factory (`app/main.py`) with CORS and routers under `/api/v1`.
  - `Settings` (pydantic-settings) with production validation rules (`app/core/config.py`).
  - Async SQLAlchemy 2.0 engine and session factory with asyncpg (`app/db/`).
  - Alembic setup and the initial migration `0001`, which enables the pgvector extension.
  - Uniform error responses with the body `{"error": {"code", "message", "details"?}}` for domain, HTTP, validation and unhandled errors (`app/core/exceptions.py`).
  - LLM provider abstraction (`app/ai/provider.py`) with `FakeProvider` (deterministic, default) and `AnthropicProvider` (official SDK, API key). Output is validated with Pydantic, and untrusted input is wrapped before it reaches a prompt.
  - `scripts/export_openapi.py` to export `openapi.json`, with `--check` to detect a stale contract.
  - Dockerfile (multi-stage, non-root, production by default) and `docker-compose.yml` with `db`, a one-shot `migrate` service and `api`.
  - GitHub Actions CI: lint, format, strict mypy, OpenAPI contract check, migrations (upgrade, drift check, reversibility), tests with a coverage gate, dependency audit (non-blocking) and an image build.
  - Unit and integration test suites.
- Health probes at the root, outside `/api/v1` (see [ADR 0002](docs/adr/0002-health-probes.md)):
  - `GET /health/live`: liveness. It has no dependencies and never touches the database. It returns `200` with `{"status": "ok"}`.
  - `GET /health/ready`: readiness. It checks the database and returns `status`, `database` and `version`. It returns `503` with the uniform error body when the database is unavailable.
- Core data model (see [ADR 0001](docs/adr/0001-core-data-model.md)). No endpoint uses it yet:
  - Models and the reversible migration `0002` for `users`, `applications`, `application_status_history` and `resumes`.
  - Repositories for each table, which translate database errors into domain exceptions.
  - `scripts/seed.py`, which creates the demo user. It is idempotent and refuses to run in production unless `--allow-production` is passed.

### Changed

- **Breaking:** `/api/v1/health` moved to `/health/ready`. The old path is removed with no alias or redirect, so it now returns `404`. The readiness response body is unchanged (`status`, `database`, `version`). Clients, uptime monitors and probes must switch to `/health/ready` (readiness) or `/health/live` (liveness). In `openapi.json`, `/api/v1/health` is removed and the two root probes are added, with the `LivenessRead` schema.
- The Dockerfile `HEALTHCHECK` now polls `GET /health/live` instead of the database-backed endpoint. A database outage no longer marks a healthy container as unhealthy.

### Notes

- **API contract, for consumers:** every error response uses the body `{"error": {...}}`, including 404, 405, 422 and 500. This differs from FastAPI's default `{"detail": ...}` shape. This is the first contract version, so no earlier release exists to compare against. Clients built on the default FastAPI error shape must read `error` instead. The contract is in `openapi.json`.
- **Health probes are unversioned:** `/health/live` and `/health/ready` sit at the root, not under `/api/v1`, so infrastructure does not depend on the API version or on future authentication. See [ADR 0002](docs/adr/0002-health-probes.md).
