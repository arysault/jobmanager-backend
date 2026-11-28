---
name: bootstrap
description: Scaffold the Jobs Manager API repo (FastAPI skeleton, DB, Alembic, AI provider, Docker Compose, CI, README).
disable-model-invocation: true
---

Scaffold this repo following `CLAUDE.md`. Never delete or overwrite `CLAUDE.md`, `.claude/` or `.gitignore` (extend `.gitignore` if needed).

1. Run `git init` if this is not a git repo yet.
2. Delegate to `orchestrator` with this plan:
   - `devops-engineer`: `.editorconfig`, `.env.example`, MIT `LICENSE`, `docker-compose.yml` (pgvector/pgvector:pg16 + api), Dockerfile, `.dockerignore`.
   - In parallel after that:
     - `api-dev`: `uv init --app`, dependencies, Settings, async session, Alembic init, `GET /api/v1/health` (checks DB), exception handler, CORS, `scripts/export_openapi.py` (with `--check`), pytest, ruff and mypy config, first `openapi.json`.
     - `llm-engineer`: `app/ai/provider.py` with `LLMProvider`, `FakeProvider`, `AnthropicProvider` stub, plus tests.
   - `devops-engineer`: GitHub Actions CI.
   - `test-engineer`, then `code-reviewer`.
   - `docs-writer`: README.
3. Verify `docker compose config` and `/check`.
4. Suggest the first commit `chore: bootstrap api` and the GitHub repo name `jobmanager-backend`.
