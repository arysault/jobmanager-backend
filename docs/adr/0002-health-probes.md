# ADR 0002: Health probes at the root

- Status: Accepted
- Date: 2026-12-03

## Context

The bootstrap exposes a single `GET /api/v1/health` (router -> `HealthService` -> `HealthRepository.ping` via `SessionDep`) that checks the database. One endpoint mixes two questions that orchestrators ask separately: "is the process alive?" (restart it if not) and "can it serve traffic?" (route to it only if so). Using a DB check for liveness means a database outage makes Docker or Cloud Run restart healthy containers in a loop, which does not fix the database and adds load. Probes are also operational, not part of the versioned product API, and must keep working when v1-wide dependencies such as auth are added.

In two sentences: liveness and readiness answer different questions, so they get two endpoints, and only readiness touches the database. Both live at the root, unversioned, so infrastructure never depends on API versions or on auth.

## Decision

- One root router `app/api/health.py` (`tags=["health"]`), mounted outside `/api/v1`.
- `GET /health/live`: liveness. No dependencies, no I/O, no DB session. Returns 200 `{"status": "ok"}` with `response_model=LivenessRead`.
- `GET /health/ready`: readiness. Same flow as the former `/api/v1/health` (router -> `HealthService` -> `HealthRepository.ping` via `SessionDep`), returns the existing `HealthRead{status, database, version}`. When the database is unreachable it returns 503 with the uniform error body produced by the central exception handler.
- `GET /api/v1/health` is removed entirely, with no alias or redirect.
- Docker `HEALTHCHECK` targets `/health/live`.
- CLAUDE.md documents the exception to the rule "endpoints under `/api/v1`": the health probes live at the root.

Schema added in `app/schemas/health.py`:

```python
class LivenessRead(BaseModel):
    status: Literal["ok"]
```

## Consequences

Positive:

- A database outage marks the instance not ready instead of triggering restart loops.
- Probes are unversioned: a future `/api/v2` or deprecation of v1 does not touch infra configuration.
- Probes sit outside any future v1-wide dependencies (auth, rate limiting, tenant resolution), so orchestrators never need credentials.
- The liveness body is minimal (`status` only), so an unauthenticated public endpoint discloses nothing about version or dependencies. Readiness keeps `version`, which is already public in the OpenAPI document.
- Liveness is cheap enough to poll frequently.

Negative / trade-offs:

- Breaking contract change: any client of `/api/v1/health` (the web client, scripts, uptime monitors) must move to `/health/ready` (or `/health/live`). Called out in `CHANGELOG.md`.
- One documented exception to the `/api/v1` prefix rule.
- `/health/ready` still exposes `version` without auth; acceptable for a public portfolio app, revisit if that changes.

API contract impact: breaking. `openapi.json` loses `/api/v1/health` and gains `/health/live` and `/health/ready` plus the `LivenessRead` schema; regenerate with `scripts/export_openapi.py`.

Migration: none. No model or database changes.

## Alternatives considered

- **Keep a single `/api/v1/health` with the DB check:** simplest, but a DB outage would restart healthy containers when used as liveness. Rejected.
- **Probes under `/api/v1/health/*`:** consistent prefix, but ties infra to API versioning and to future v1-wide auth dependencies. Rejected.
- **Keep `/api/v1/health` as a deprecated alias:** softer migration, but two paths to maintain for a pre-release API with one known client. Rejected.
- **Kubernetes-style `/healthz` and `/readyz`:** common convention, but `/health/live` and `/health/ready` are self-explanatory and group under one router. Rejected as a matter of taste, not substance.

## Follow-ups

- Cloud Run probe wiring once `infra/terraform/` exists: liveness probe -> `/health/live`, startup probe -> `/health/ready`.
- Update uptime monitoring and any web client usage of `/api/v1/health`.