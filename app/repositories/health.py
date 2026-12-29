from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseUnavailableError

__all__ = ["DatabaseUnavailableError", "HealthRepository"]


class HealthRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def ping(self) -> None:
        # Deliberately broader than translate_db_errors: for a readiness probe any
        # SQLAlchemy or network failure means "database unavailable".
        try:
            await self._session.execute(text("SELECT 1"))
        except (SQLAlchemyError, OSError) as exc:
            raise DatabaseUnavailableError() from exc
