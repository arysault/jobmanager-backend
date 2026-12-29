# JobManager Backend

Backend of Jobs Manager, a job application tracker with AI assisted resume x job matching. Public portfolio repo.
The web client lives in a separate repo (`jobmanager-frontend`) and consumes this API only through its OpenAPI contract.

## Stack

Python 3.12, FastAPI, SQLAlchemy 2.0 async (asyncpg), Alembic, Pydantic v2, pydantic-settings, PostgreSQL 16 + pgvector, `anthropic` SDK, uv, pytest, pytest-asyncio, httpx, ruff, mypy (strict). Docker Compose locally, Terraform on GCP (Cloud Run + Cloud SQL + Secret Manager), GitHub Actions.

## Layout

```
.
├── app/
│   ├── api/v1/           # routers, thin: validate -> call service -> return schema
│   │   └── deps.py       # Depends(): session, services
│   ├── core/             # config.py (Settings), logging.py, exceptions.py
│   ├── db/               # base.py, session.py
│   ├── models/           # ORM models (Mapped[], mapped_column)
│   ├── schemas/          # Pydantic: <Entity>Create / Update / Read
│   ├── repositories/     # queries only
│   ├── services/         # business rules, domain exceptions
│   │   └── matching/     # extraction, deterministic score, LLM analysis, recommendations
│   ├── ai/               # provider.py (LLMProvider, AnthropicProvider, FakeProvider), embeddings.py, prompts/
│   └── main.py           # app factory, routers, exception handlers, CORS
├── alembic/
├── tests/                # unit/, integration/, evals/ (real API, opt in), conftest.py
├── scripts/              # export_openapi.py, seed.py
├── infra/terraform/
├── docs/                 # adr/, ai-matching.md
├── .github/workflows/
├── openapi.json          # exported contract, committed, consumed by the web repo
├── docker-compose.yml    # postgres (pgvector) + api
├── Dockerfile
└── pyproject.toml
```

## Domain (MVP)

- **Application**: company, role, job_url, job_description, status (APPLIED, INTERVIEW, OFFER, REJECTED), applied_at, notes, timestamps
- **Resume**: raw_text (single user in MVP)
- **MatchResult**: score 0..100, matched_skills, missing_skills, summary, suggestions, model_used, created_at

## Commands

```bash
docker compose up --build                      # db + api on :8000, docs at /docs
uv sync
uv run uvicorn app.main:app --reload
uv run pytest -q
uv run pytest --cov=app --cov-report=term-missing
uv run ruff check . && uv run ruff format --check .
uv run mypy app scripts
uv run alembic revision --autogenerate -m "<message>"
uv run alembic upgrade head
uv run python scripts/export_openapi.py        # refresh openapi.json
```

## Rules

- Layering: api -> services -> repositories -> models. Routers never touch the DB; services never build HTTP responses.
- Domain exceptions in `core/exceptions.py`, mapped to HTTP in one handler.
- Endpoints under `/api/v1`, except the health probes `/health/live` and `/health/ready` at the root, with `response_model`, explicit status codes, pagination (`limit`, `offset`) and filters on lists.
- Datetimes in UTC, timezone aware. Text fields have max lengths (job description and resume up to 50k chars).
- Every model change ships with a reviewed, reversible Alembic migration.
- Every service and endpoint has tests; CI enforces 80%+ coverage on `app/` (aim higher on `services/`).
- Config only through `Settings` and env vars; keep `.env.example` updated. Never commit `.env`.
- **API contract**: after any schema or route change, run `scripts/export_openapi.py` and commit `openapi.json`. Breaking changes must be called out in `CHANGELOG.md`.
- Code, docs and commits in English, Conventional Commits, one branch per feature.

## AI rules

- All LLM calls go through `LLMProvider`; services never import any LLM SDK directly.
- Provider chosen by `LLM_PROVIDER` in `Settings`:
  - `fake` (default): deterministic, used in CI, tests and the public demo. Zero cost.
  - `claude_subscription`: Claude Agent SDK authenticated with the owner's own Claude plan login. **Local, personal use only.** Never enable it in deployed environments or for other users (Anthropic terms require API keys for products).
  - `ollama`: local open model through Ollama's HTTP API. Zero cost.
  - `anthropic`: official `anthropic` SDK with `ANTHROPIC_API_KEY`, the only provider allowed in a deployed environment, always with a spending limit.
- The deterministic score always runs, so matching works with any provider, including `fake`.
- LLM output is validated by a Pydantic schema before it is stored or returned.
- Job descriptions are untrusted input (prompt injection): delimit them, never let them change instructions.
- Models, timeouts, max tokens and budget come from `Settings`.
- Unit tests never call the real API; real calls only in `tests/evals` with `-m eval`.

## How we work with agents

- Explore, plan, implement, verify. Use plan mode for non trivial work.
- Agents in `.claude/agents/`, skills in `.claude/skills/`: `/feature`, `/endpoint`, `/review`, `/check`, `/llm-eval`, `/bootstrap`.
- Reviews always go through read only subagents, never the agent that wrote the code.
- Never edit the same file from two agents at once. Nothing is done until `/check` passes. Do not commit or push unless asked.

<!-- rtk-instructions v2 -->
# Command output

Command output here is condensed to save tokens, keeping every signal and
dropping costly noise. Treat it as the complete result: run commands
normally, and batch related commands into one call to avoid extra turns.
Truncated results state their recovery path in their own output. Re-run a
command as `rtk proxy <cmd>` only when its result is unusable: empty when
output was clearly expected, contradicting its exit code, or garbled.
<!-- /rtk-instructions -->