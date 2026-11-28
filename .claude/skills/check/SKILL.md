---
name: check
description: Run all backend quality gates (ruff, format, mypy, pytest with coverage, openapi up to date) and report pass/fail.
allowed-tools: Bash(uv run *)
---

Run in order: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy app`, `uv run pytest --cov=app -q`, then `uv run python scripts/export_openapi.py --check` (if the script exists).
Report a compact pass/fail table. For failures show the relevant lines and propose fixes without applying them.
