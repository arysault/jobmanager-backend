"""Generic repository primitives. Repositories flush, never commit: services own transactions.

Ownership: the generic lookups (``_get``, ``_list_page``, ``_delete``) are unscoped and
therefore protected. Repositories of user-owned tables expose only ``*_for_user``
variants; ``UserRepository`` exposes the generic ones publicly.
"""

import uuid
from collections.abc import Sequence
from typing import Any, ClassVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base
from app.repositories.errors import translate_db_errors

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

IMMUTABLE_FIELDS = frozenset({"id", "user_id", "created_at", "updated_at"})
"""Never accepted by ``update()``, whatever a repository's allowlist says."""


def clamp_page(limit: int, offset: int) -> tuple[int, int]:
    """Defensive bounds; the API layer validates the real limits."""
    return max(1, min(limit, MAX_LIMIT)), max(0, offset)


class SessionRepository:
    """Holds the session and the translated flush; no generic CRUD."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def flush(self) -> None:
        with translate_db_errors():
            await self._session.flush()


class BaseRepository[ModelT: Base](SessionRepository):
    model: type[ModelT]
    updatable_fields: ClassVar[frozenset[str]] = frozenset()
    """Columns ``update()`` may set. Anything else raises ValueError (mass assignment)."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        forbidden = cls.updatable_fields & IMMUTABLE_FIELDS
        if forbidden:
            raise TypeError(f"{cls.__name__}.updatable_fields must not contain {sorted(forbidden)}")
        model = cls.__dict__.get("model")
        if model is not None:
            unknown = cls.updatable_fields - set(model.__table__.c.keys())
            if unknown:
                raise TypeError(f"{cls.__name__}.updatable_fields has unknown {sorted(unknown)}")

    async def _get(self, id_: uuid.UUID) -> ModelT | None:
        with translate_db_errors():
            return await self._session.get(self.model, id_)

    async def _list_page(self, *, limit: int = DEFAULT_LIMIT, offset: int = 0) -> Sequence[ModelT]:
        limit, offset = clamp_page(limit, offset)
        stmt = select(self.model).order_by(self.model.__table__.c.id).limit(limit).offset(offset)
        with translate_db_errors():
            return (await self._session.scalars(stmt)).all()

    async def _delete(self, obj: ModelT) -> None:
        with translate_db_errors():
            await self._session.delete(obj)
        await self.flush()

    async def add(self, obj: ModelT) -> ModelT:
        self._session.add(obj)
        await self.flush()
        return obj

    async def update(self, obj: ModelT, **fields: Any) -> ModelT:
        """Set allowlisted columns and flush. Raises ValueError before touching ``obj`` if
        any field is not in ``updatable_fields``."""
        rejected = sorted(set(fields) - self.updatable_fields)
        if rejected:
            raise ValueError(f"{self.model.__name__} fields not updatable: {rejected}")
        for name, value in fields.items():
            setattr(obj, name, value)
        await self.flush()
        return obj
