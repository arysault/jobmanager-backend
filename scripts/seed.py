"""Idempotently create the single-user MVP demo user (ADR 0001)."""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.exceptions import ConflictError  # noqa: E402
from app.db.session import build_engine, build_session_factory  # noqa: E402
from app.models.user import User  # noqa: E402
from app.repositories.user import UserRepository  # noqa: E402

DEMO_USER_EMAIL = "demo@jobmanager.local"
DEMO_USER_NAME = "Demo User"


async def seed() -> bool:
    """Return True if the demo user was created, False if it already existed."""
    engine = build_engine()
    try:
        factory = build_session_factory(engine)
        async with factory() as session:
            repo = UserRepository(session)
            if await repo.get_by_email(DEMO_USER_EMAIL) is not None:
                return False
            try:
                await repo.add(User(email=DEMO_USER_EMAIL, name=DEMO_USER_NAME))
                await session.commit()
            except ConflictError:
                # Created concurrently between the lookup and the insert.
                await session.rollback()
                return False
            return True
    finally:
        await engine.dispose()


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-production",
        action="store_true",
        help="allow running when ENVIRONMENT=production (refused by default)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if get_settings().environment == "production" and not args.allow_production:
        print(
            "refusing to seed: ENVIRONMENT=production (pass --allow-production to override)",
            file=sys.stderr,
        )
        return 2
    created = asyncio.run(seed())
    print(f"demo user {DEMO_USER_EMAIL} {'created' if created else 'already exists'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
