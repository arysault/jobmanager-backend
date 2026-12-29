# Jobs Manager API

![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165+-009688.svg)

Backend of Jobs Manager, a job application tracker with AI assisted resume x job matching. The web client is the separate `jobmanager-frontend` repository. It consumes this API only through the OpenAPI contract in [`openapi.json`](openapi.json).

**Status: bootstrap.** The application factory, configuration, async database access, migrations, LLM provider abstraction, health probes, Docker setup and CI are in place, along with the core data model: tables and repositories for users, applications, status history and resumes (see [ADR 0001](docs/adr/0001-core-data-model.md)). The services and endpoints for Applications (tracking with status) and Resume (raw text, single user), and all of MatchResult (deterministic score plus LLM analysis), are planned but not implemented yet. The only endpoints today are the health probes `GET /health/live` and `GET /health/ready`.

## Stack

- Python 3.12, FastAPI, Pydantic v2, pydantic-settings
- SQLAlchemy 2.0 (async) with asyncpg, Alembic
- PostgreSQL 16 with pgvector (`pgvector/pgvector:pg16`)
- Anthropic Python SDK (`anthropic`), used only behind the LLM provider interface
- uv, pytest, pytest-asyncio, httpx, ruff, mypy (strict)
- Docker and Docker Compose; GitHub Actions
- Terraform on GCP (Cloud Run, Cloud SQL, Secret Manager): planned

## Architecture

Layering: `api -> services -> repositories -> models`.

- **Routers** (`app/api/health.py`, `app/api/v1/`) validate input, call a service and return a response schema. They never touch the database.
- **Services** (`app/services`) hold business rules and raise domain exceptions. They never build HTTP responses.
- **Repositories** (`app/repositories`) contain queries only.
- **Domain exceptions** (`app/core/exceptions.py`) are mapped to HTTP status codes in one place, `register_exception_handlers`, which also maps FastAPI, Starlette and unhandled errors.
- **LLM calls** go through `LLMProvider` (`app/ai/provider.py`). Services never import an LLM SDK.

```
   HTTP client (jobmanager-frontend, curl, /docs)
                    |
                    v
   +--------------------------------+
   | api/v1   routers, deps         |   validate -> call service -> return schema
   +----------------+---------------+
                    |
                    v
   +--------------------------------+        +----------------------------+
   | services  rules, domain errors |------->| ai/  LLMProvider (planned  |
   +----------------+---------------+        | for matching)              |
                    |                        +----------------------------+
                    v
   +--------------------------------+
   | repositories  queries only     |
   +----------------+---------------+
                    |
                    v
   +--------------------------------+
   | models / db   SQLAlchemy async |-----> PostgreSQL 16 + pgvector
   +--------------------------------+

   DomainError -> core/exceptions.py -> one handler set -> {"error": {...}}
```

### Error responses

Every error, including 404, 405, 422 and 500, uses the same body:

```json
{"error": {"code": "service_unavailable", "message": "database unavailable"}}
```

- `code` is a stable machine-readable string: the domain code (for example `not_found`, `conflict`, `service_unavailable`), the lower-cased HTTP reason for other 4xx responses (for example `method_not_allowed`), `validation_error` for 422, `internal_error` for unhandled errors, and `http_error` for other 5xx responses.
- `message` is human-readable.
- `details` (optional) is present only for validation errors: a list of `{"loc", "msg", "type"}` items.

This differs from FastAPI's default `{"detail": ...}` shape. See [CHANGELOG.md](CHANGELOG.md).

### Directory layout

```
.
├── app/
│   ├── __init__.py          # __version__
│   ├── main.py              # app factory, lifespan, CORS, routers, exception handlers
│   ├── api/health.py        # root health probes (/health/live, /health/ready)
│   ├── api/deps.py          # shared dependencies (session, health service)
│   ├── api/v1/              # router.py, deps.py
│   ├── core/                # config.py (Settings), exceptions.py, hashing.py, logging.py
│   ├── db/                  # base.py (declarative base), session.py (engine, sessions)
│   ├── ai/                  # provider.py (LLMProvider, FakeProvider, AnthropicProvider),
│   │                        # embeddings.py and prompts/ (placeholders)
│   ├── models/              # User, Application, ApplicationStatusHistory, Resume
│   ├── repositories/        # one per model, health.py, base.py, errors.py
│   ├── schemas/             # health.py
│   └── services/            # health.py; matching/ (placeholder)
├── alembic/                 # env.py, versions/ (0001 pgvector, 0002 core tables)
├── docs/adr/                # architecture decision records
├── scripts/                 # export_openapi.py, seed.py
├── tests/                   # conftest.py, unit/, integration/
├── openapi.json             # exported API contract (committed)
├── alembic.ini
├── docker-compose.yml       # db, migrate, api
├── Dockerfile
├── pyproject.toml
├── uv.lock
├── .github/workflows/ci.yml
└── LICENSE
```

Planned and not in the repository yet: `docs/ai-matching.md` (design notes), `infra/terraform/` and `tests/evals/`.

## AI matching

Matching is planned, not implemented. The design:

- A **deterministic score** always runs, so matching works with any provider, including `fake`.
- An **LLM analysis** adds matched and missing skills, a summary and suggestions. It goes through the provider selected by `LLM_PROVIDER`.
- LLM output is validated against a Pydantic schema before it is stored or returned. Output schemas must have fixed properties; open maps are rejected.
- Job descriptions and resumes are **untrusted input**. They are HTML-escaped and wrapped in XML-style tags (`wrap_untrusted`), and the system prompt forbids following instructions found inside them.
- Design notes will live in `docs/ai-matching.md` (planned).

### Provider modes

| `LLM_PROVIDER` | Status | Intended use | Notes |
|---|---|---|---|
| `fake` (default) | Implemented | CI, tests, public demo | Deterministic, no network, zero cost. Output is synthesised from the schema or from canned responses. |
| `anthropic` | Implemented | Deployed environments | Official `anthropic` SDK with `ANTHROPIC_API_KEY`. The only provider allowed in a deployed environment besides `fake`. Use a spending limit on the API key. |
| `claude_subscription` | Not implemented | Owner's local use only | Claude Agent SDK with the owner's own Claude plan login. **Local, personal use only.** Never in deployed environments or for other users, because Anthropic's terms require API keys for products. Settings rejects it unless `ENVIRONMENT=local`. |
| `ollama` | Not implemented | Local open model | Ollama HTTP API at `OLLAMA_BASE_URL`. Zero cost. Settings rejects it in production. |

Notes:

- `claude_subscription` and `ollama` are accepted by Settings but the provider factory raises `NotImplementedError` for them.
- `LLM_MONTHLY_BUDGET_USD` is read and carried by the Anthropic provider, but it is not enforced yet (there is a TODO in `app/ai/provider.py`). Until it is, set the spending limit in the Anthropic console.
- No endpoint uses the provider factory yet.

## Configuration

Settings are read from environment variables (case-insensitive) and from `.env` in the working directory. Copy `.env.example` to `.env` to start. Never commit `.env`.

| Variable | Default | Description |
|---|---|---|
| `APP_NAME` | `jobmanager-api` | Application name. |
| `ENVIRONMENT` | `local` | `local`, `test` or `production`. The container image sets `production`. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. |
| `DATABASE_URL` | `postgresql+asyncpg://jobmanager:jobmanager@localhost:5432/jobmanager` | Async SQLAlchemy URL. |
| `CORS_ORIGINS` | `["http://localhost:5173", "http://localhost:3000"]` | JSON list of allowed origins. |
| `LLM_PROVIDER` | `fake` | `fake`, `anthropic`, `claude_subscription` or `ollama` (see above). |
| `ANTHROPIC_API_KEY` | unset | Required when `LLM_PROVIDER=anthropic`. Blank values are treated as unset. |
| `LLM_MODEL` | `claude-sonnet-5-5` | Model identifier passed to the provider. |
| `LLM_TIMEOUT_SECONDS` | `30` | Request timeout, greater than 0 and at most 120. |
| `LLM_MAX_TOKENS` | `2048` | Maximum output tokens, 1 to 16384. |
| `LLM_MAX_RETRIES` | `1` | SDK retries for transient failures, 0 to 5. |
| `LLM_MONTHLY_BUDGET_USD` | `5.0` | Monthly budget in USD, not enforced yet (see above). |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama endpoint (provider not implemented yet). |

Docker Compose also reads `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` (default `jobmanager` for each) and `LLM_PROVIDER` from the shell or `.env` for variable substitution.

### Validation rules

Enforced by `Settings` at startup:

- `claude_subscription` is rejected unless `ENVIRONMENT=local`.
- `LLM_PROVIDER=anthropic` requires a non-blank `ANTHROPIC_API_KEY`.
- `ENVIRONMENT=production` allows only `LLM_PROVIDER` `anthropic` or `fake`.
- `ENVIRONMENT=production` rejects a `DATABASE_URL` whose host is `localhost`, `127.0.0.1`, `::1` or `0.0.0.0`. This includes the default URL, so a production process needs `DATABASE_URL` set.
- `ENVIRONMENT=production` rejects `*` in `CORS_ORIGINS`.

## Quickstart

### Docker Compose

```bash
cp .env.example .env        # optional, see Configuration
docker compose up --build
```

Services:

- `db`: PostgreSQL 16 with pgvector, port bound to `127.0.0.1:5432`, with a health check.
- `migrate`: one-shot `alembic upgrade head`. It starts after `db` is healthy.
- `api`: uvicorn on `http://localhost:8000` (bound to `127.0.0.1`). It starts after `migrate` succeeds. Interactive docs are at `http://localhost:8000/docs`.

Compose sets `ENVIRONMENT=local`.

### Local with uv

Requires Python 3.12 (uv installs it from `.python-version`) and Docker for the database.

```bash
uv sync
docker compose up -d db
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

The local database URL default matches the Compose database. Check the API:

```bash
curl http://localhost:8000/health/ready
```

```json
{"status": "ok", "database": "ok", "version": "0.1.0"}
```

```bash
curl http://localhost:8000/health/live
```

```json
{"status": "ok"}
```

Liveness (`/health/live`) never touches the database, while readiness (`/health/ready`) checks it; see [ADR 0002](docs/adr/0002-health-probes.md).

If the database is unreachable, `/health/ready` returns `503` with the error body shown above; `/health/live` still returns `200`.

## Commands

```bash
docker compose up --build                       # db + migrate + api on :8000, docs at /docs
uv sync                                         # install dependencies
uv run uvicorn app.main:app --reload            # run the API locally
uv run pytest -q                                # tests (eval tests excluded by default)
uv run pytest --cov=app --cov-report=term-missing
uv run ruff check . && uv run ruff format --check .
uv run mypy app scripts
uv run alembic upgrade head                     # apply migrations
uv run python scripts/seed.py                   # create the demo user (idempotent)
uv run alembic revision --autogenerate -m "<message>"
uv run python scripts/export_openapi.py         # regenerate openapi.json
uv run python scripts/export_openapi.py --check # exit 1 if openapi.json is stale
```

## Testing

- **Unit tests** (`tests/unit/`): no external services. They cover configuration rules, the app factory, exception handlers, the database layer, the LLM provider and the OpenAPI export.
- **Integration tests** (`tests/integration/`, marker `integration`): need PostgreSQL reachable at `DATABASE_URL`. Without a database, the health check test is skipped. With `REQUIRE_DB=1` it fails instead. CI sets `REQUIRE_DB=1`.
- **Evals** (marker `eval`): intended for real LLM API calls. They are excluded by default (`addopts = -m "not eval"` in `pyproject.toml`) and run only with `uv run pytest -m eval`. No eval tests exist yet, and they never run in CI.
- **Coverage gate**: `fail_under = 80` in `[tool.coverage.report]`, applied with `--cov`. The coverage source is `app`.

## API contract

`openapi.json` is committed and is the contract the frontend consumes. Regenerate it with `uv run python scripts/export_openapi.py` after any schema or route change. The export needs no database. CI runs `--check` and fails if the file is stale or missing. Breaking changes are listed in [CHANGELOG.md](CHANGELOG.md).

## CI

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests.

The `test` job runs on Ubuntu with a `pgvector/pgvector:pg16` service, `ENVIRONMENT=test`, `LLM_PROVIDER=fake` and `REQUIRE_DB=1`:

1. `ruff check` and `ruff format --check`
2. `mypy app scripts` (strict)
3. `export_openapi.py --check`
4. `alembic upgrade head`, then `alembic check` (models match migrations)
5. Migration reversibility: `alembic downgrade base`, then `alembic upgrade head`
6. `pytest --cov=app`
7. Dependency audit with `pip-audit` (non-blocking)

The `docker` job builds the image without pushing it.

## Deployment

Planned target: Google Cloud Run, Cloud SQL for PostgreSQL and Secret Manager, provisioned with Terraform in `infra/terraform/` (not yet in the repository).

The `Dockerfile` is a multi-stage build on `python:3.12-slim`. It installs locked dependencies with uv, runs as a non-root user, and defaults to `ENVIRONMENT=production`, so the production rules above apply. The container listens on `$PORT` (default 8000), does not trust proxy headers (deliberately, see the comment in the `Dockerfile`), and has a health check on `/health/live`.

The container does not run migrations. Run `alembic upgrade head` as a separate job before starting or updating the service.

## License

MIT. See [LICENSE](LICENSE).
