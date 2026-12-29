import uuid
from collections.abc import Sequence
from typing import ClassVar

from sqlalchemy import select

from app.models.resume import Resume
from app.repositories.base import DEFAULT_LIMIT, BaseRepository, clamp_page
from app.repositories.errors import translate_db_errors


class ResumeRepository(BaseRepository[Resume]):
    """User-owned: every lookup is scoped by ``user_id``.

    ``is_active`` is deliberately not updatable: use ``set_active``, which keeps the
    one-active-resume invariant.
    """

    model = Resume
    updatable_fields: ClassVar[frozenset[str]] = frozenset({"raw_text", "content_hash"})

    async def list_for_user(
        self, user_id: uuid.UUID, *, limit: int = DEFAULT_LIMIT, offset: int = 0
    ) -> Sequence[Resume]:
        limit, offset = clamp_page(limit, offset)
        stmt = (
            select(Resume)
            .where(Resume.user_id == user_id)
            .order_by(Resume.created_at.desc(), Resume.id)
            .limit(limit)
            .offset(offset)
        )
        with translate_db_errors():
            return (await self._session.scalars(stmt)).all()

    async def get_for_user(self, user_id: uuid.UUID, resume_id: uuid.UUID) -> Resume | None:
        stmt = select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
        with translate_db_errors():
            return (await self._session.scalars(stmt)).one_or_none()

    async def delete_for_user(self, user_id: uuid.UUID, resume_id: uuid.UUID) -> bool:
        """Delete the resume if ``user_id`` owns it; False when missing or not owned."""
        resume = await self.get_for_user(user_id, resume_id)
        if resume is None:
            return False
        await self._delete(resume)
        return True

    async def get_active(self, user_id: uuid.UUID) -> Resume | None:
        # Bare boolean column (not .is_(True)) so the predicate matches the partial index.
        stmt = select(Resume).where(Resume.user_id == user_id, Resume.is_active)
        with translate_db_errors():
            return (await self._session.scalars(stmt)).one_or_none()

    async def get_by_content_hash(self, user_id: uuid.UUID, content_hash: str) -> Resume | None:
        stmt = select(Resume).where(Resume.user_id == user_id, Resume.content_hash == content_hash)
        with translate_db_errors():
            return (await self._session.scalars(stmt)).one_or_none()

    async def set_active(self, user_id: uuid.UUID, resume_id: uuid.UUID) -> Resume | None:
        """Make ``resume_id`` the user's only active resume; None if not owned.

        ORM updates (not a bulk UPDATE) so ``updated_at`` is refreshed through
        eager_defaults on every touched row. The others are deactivated and flushed
        first, then the target is activated: the partial unique index on
        (user_id) WHERE is_active is checked per statement.
        """
        target = await self.get_for_user(user_id, resume_id)
        if target is None:
            return None
        stmt = select(Resume).where(
            Resume.user_id == user_id, Resume.is_active, Resume.id != resume_id
        )
        with translate_db_errors():
            others = (await self._session.scalars(stmt)).all()
        if others:
            for other in others:
                other.is_active = False
            await self.flush()
        if not target.is_active:
            target.is_active = True
            await self.flush()
        return target
