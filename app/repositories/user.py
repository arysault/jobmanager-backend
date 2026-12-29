import uuid
from collections.abc import Sequence
from typing import ClassVar

from sqlalchemy import func, select

from app.models.user import User
from app.repositories.base import DEFAULT_LIMIT, BaseRepository
from app.repositories.errors import translate_db_errors


class UserRepository(BaseRepository[User]):
    """Users are the ownership root, so unscoped lookups are public here."""

    model = User
    updatable_fields: ClassVar[frozenset[str]] = frozenset({"email", "name"})

    async def get(self, user_id: uuid.UUID) -> User | None:
        return await self._get(user_id)

    async def list_page(self, *, limit: int = DEFAULT_LIMIT, offset: int = 0) -> Sequence[User]:
        """Users ordered by id, clamped pagination."""
        return await self._list_page(limit=limit, offset=offset)

    async def delete(self, user: User) -> None:
        """Delete the user; the database cascades to applications, resumes and history."""
        await self._delete(user)

    async def get_by_email(self, email: str) -> User | None:
        """Case-insensitive lookup, served by the unique index on lower(email)."""
        stmt = select(User).where(func.lower(User.email) == func.lower(email))
        with translate_db_errors():
            return (await self._session.scalars(stmt)).one_or_none()
