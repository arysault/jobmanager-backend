import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select

from app.models.application import Application
from app.models.application_status_history import ApplicationStatusHistory
from app.models.enums import ApplicationStatus
from app.repositories.base import SessionRepository
from app.repositories.errors import translate_db_errors


class ApplicationStatusHistoryRepository(SessionRepository):
    """Append-only: rows are added and listed, never updated or deleted.

    Rows are written by services in the same transaction as the status change; they
    disappear only through the ON DELETE CASCADE from applications.
    """

    async def add(
        self,
        user_id: uuid.UUID,
        application_id: uuid.UUID,
        from_status: ApplicationStatus | None,
        to_status: ApplicationStatus,
        changed_at: datetime | None = None,
    ) -> ApplicationStatusHistory | None:
        """Append a row if ``user_id`` owns the application, else return None.

        ``changed_at`` defaults to the database ``clock_timestamp()``.
        """
        owned = select(Application.id).where(
            Application.id == application_id, Application.user_id == user_id
        )
        with translate_db_errors():
            if await self._session.scalar(owned) is None:
                return None
        row = ApplicationStatusHistory(
            application_id=application_id, from_status=from_status, to_status=to_status
        )
        if changed_at is not None:
            row.changed_at = changed_at
        self._session.add(row)
        await self.flush()
        return row

    async def list_for_application(
        self, user_id: uuid.UUID, application_id: uuid.UUID
    ) -> Sequence[ApplicationStatusHistory]:
        """Chronological history, scoped to the owner through applications.user_id."""
        stmt = (
            select(ApplicationStatusHistory)
            .join(Application, Application.id == ApplicationStatusHistory.application_id)
            .where(
                ApplicationStatusHistory.application_id == application_id,
                Application.user_id == user_id,
            )
            .order_by(
                ApplicationStatusHistory.changed_at,
                ApplicationStatusHistory.created_at,
                ApplicationStatusHistory.id,
            )
        )
        with translate_db_errors():
            return (await self._session.scalars(stmt)).all()
