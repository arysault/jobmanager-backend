"""scripts/seed.py against real PostgreSQL, inside the per-test rolled back transaction.

``seed()`` builds its own engine and session factory; the factory is swapped for one bound
to the test connection (savepoint mode), so its ``commit()`` never escapes the test.
"""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.models import User
from app.repositories.user import UserRepository

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed.py"


@pytest.fixture(scope="module")
def seed_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("seed_script", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
async def seeded_env(
    db_session: AsyncSession, seed_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> AsyncSession:
    connection = db_session.bind

    def factory(_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
        return async_sessionmaker(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    monkeypatch.setattr(seed_module, "build_session_factory", factory)
    # Start from a known state: the developer DB may already contain the demo user.
    await db_session.execute(
        delete(User).where(func.lower(User.email) == seed_module.DEMO_USER_EMAIL.lower())
    )
    await db_session.flush()
    return db_session


async def _demo_users(session: AsyncSession, email: str) -> int:
    stmt = select(func.count()).select_from(User).where(func.lower(User.email) == email.lower())
    return int(await session.scalar(stmt) or 0)


async def test_seed_is_idempotent(seeded_env: AsyncSession, seed_module: ModuleType) -> None:
    email = seed_module.DEMO_USER_EMAIL
    assert await _demo_users(seeded_env, email) == 0

    assert await seed_module.seed() is True
    assert await _demo_users(seeded_env, email) == 1
    user = await UserRepository(seeded_env).get_by_email(email)
    assert user is not None
    assert user.name == seed_module.DEMO_USER_NAME

    assert await seed_module.seed() is False
    assert await _demo_users(seeded_env, email) == 1


async def test_seed_concurrent_insert_returns_false(
    seeded_env: AsyncSession, seed_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lookup misses but the insert conflicts (created concurrently): no crash, False."""
    email = seed_module.DEMO_USER_EMAIL
    seeded_env.add(User(email=email.upper(), name="Racer"))
    await seeded_env.flush()

    async def miss(_self: Any, _email: str) -> None:
        return None

    monkeypatch.setattr(seed_module.UserRepository, "get_by_email", miss)
    assert await seed_module.seed() is False
    assert await _demo_users(seeded_env, email) == 1


def test_main_reports_result(
    seed_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def fake_seed() -> bool:
        return True

    monkeypatch.setattr(seed_module, "seed", fake_seed)
    assert seed_module.main([]) == 0
    assert "created" in capsys.readouterr().out
