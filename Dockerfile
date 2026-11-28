FROM ghcr.io/astral-sh/uv:0.13.10 AS uv

FROM python:3.12-slim AS builder
COPY --from=uv /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0
WORKDIR /app

# Dependencies first for layer caching.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project --no-dev

# scripts/ is not needed at runtime. alembic/ stays: a migration job uses this image.
COPY pyproject.toml uv.lock alembic.ini ./
COPY app ./app
COPY alembic ./alembic
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

FROM python:3.12-slim AS runtime
# Fail closed: production unless overridden (docker compose sets ENVIRONMENT=local).
ENV ENVIRONMENT=production \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
# Code and venv stay root-owned and read-only for the app user; nothing needs to be writable.
COPY --from=builder /app /app
USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os,sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ.get('PORT','8000'), timeout=3).status == 200 else 1)"]

# Migrations are NOT run here: use a separate job/service (`alembic upgrade head`).
# Cloud Run injects PORT. Proxy headers are deliberately NOT trusted: do not use
# request.client.host for security decisions. If the client IP or scheme is needed behind
# Cloud Run, parse X-Forwarded-For from the right with a known hop count.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
