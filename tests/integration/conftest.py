"""Integration fixtures: real PostgreSQL, one rolled back transaction per test (ADR 0001).

The database is the Docker Compose / CI Postgres pointed to by ``DATABASE_URL``. When it
is unreachable the tests are skipped, unless ``REQUIRE_DB=1`` (CI), in which case they fail.

Safety guard: migrations run and rows are written, so the target must look disposable:
``ENVIRONMENT`` in {local, test} AND (a local/compose host, or a database name ending in
``_test``, or ``ALLOW_INTEGRATION_DB=1``). Otherwise the tests skip (fail with REQUIRE_DB=1)
before connecting.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from alembic import command
from app.core.config import get_settings

ROOT = Path(__file__).resolve().parents[2]
SAFE_ENVIRONMENTS = frozenset({"local", "test"})
SAFE_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "db"})


def require_db() -> bool:
    return os.environ.get("REQUIRE_DB") == "1"


def unsafe_target_reason(environment: str, database_url: str, allow_any: bool) -> str | None:
    """Why the configured database must not be used by integration tests, or None.

    The reason never contains the URL (it may embed credentials).
    """
    if environment not in SAFE_ENVIRONMENTS:
        return f"ENVIRONMENT={environment!r} is not local/test"
    url = make_url(database_url)
    if url.host in SAFE_HOSTS or (url.database or "").endswith("_test") or allow_any:
        return None
    return "database is not local and not *_test (set ALLOW_INTEGRATION_DB=1 to override)"


def run_in_thread[T](fn: Callable[..., T], *args: Any) -> T:
    """Run blocking code (alembic env.py calls asyncio.run) away from any running loop."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(fn, *args).result()


def alembic_config() -> Config:
    """Alembic config without an ini file, so env.py does not reconfigure logging.

    env.py takes the URL from ``get_settings().database_url``.
    """
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    return cfg


def resolve_database_url() -> str:
    """Settings URL, with ``localhost`` pinned to IPv4.

    On Windows ``localhost`` tries ``::1`` first and every new connection pays a ~2 s
    fallback; the per-test NullPool engines would make the suite very slow.
    """
    url = make_url(get_settings().database_url)
    if url.host == "localhost":
        url = url.set(host="127.0.0.1")
    return url.render_as_string(hide_password=False)


async def _ping(url: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool, connect_args={"timeout": 5})
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    finally:
        await engine.dispose()


def skip_or_fail(reason: str) -> None:
    if require_db():
        pytest.fail(f"{reason} (REQUIRE_DB=1)")
    pytest.skip(f"{reason} (set REQUIRE_DB=1 to make this fail)")


@pytest.fixture(scope="session")
def database_url() -> str:
    """Reachable database URL, migrated to head once per session."""
    get_settings.cache_clear()
    settings = get_settings()
    reason = unsafe_target_reason(
        settings.environment,
        settings.database_url,
        os.environ.get("ALLOW_INTEGRATION_DB") == "1",
    )
    if reason is not None:
        skip_or_fail(f"unsafe integration database: {reason}")
    url = resolve_database_url()
    try:
        run_in_thread(asyncio.run, _ping(url))
    except Exception as exc:
        skip_or_fail(f"database unreachable: {type(exc).__name__}")
    run_in_thread(command.upgrade, alembic_config(), "head")
    return url


@pytest.fixture
async def db_session(database_url: str) -> AsyncIterator[AsyncSession]:
    """AsyncSession joined to an outer transaction that is always rolled back.

    ``join_transaction_mode="create_savepoint"`` turns session commits/rollbacks into
    savepoint operations, so code under test may commit without leaking data. A fresh
    NullPool engine per test keeps everything on the function-scoped event loop.
    """
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            session = AsyncSession(
                bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
            )
            try:
                yield session
            finally:
                await session.close()
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()
