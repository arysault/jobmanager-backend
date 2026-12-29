import uuid
from collections.abc import Sequence
from typing import ClassVar

from sqlalchemy import func, select

from app.models.application import Application
from app.models.enums import ApplicationStatus
from app.repositories.base import DEFAULT_LIMIT, BaseRepository, clamp_page
from app.repositories.errors import translate_db_errors

BOARD_POSITION_GAP = 1000


class ApplicationRepository(BaseRepository[Application]):
    """User-owned: every lookup is scoped by ``user_id``."""

    model = Application
    updatable_fields: ClassVar[frozenset[str]] = frozenset(
        {
            "company",
            "role",
            "job_url",
            "job_description",
            "job_hash",
            "status",
            "board_position",
            "applied_at",
            "source",
            "notes",
        }
    )

    async def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        status: ApplicationStatus | None = None,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
    ) -> Sequence[Application]:
        """Without status: list view, newest applied first (NULL applied_at first, as in
        the (user_id, applied_at DESC) index). With status: board column order."""
        limit, offset = clamp_page(limit, offset)
        stmt = select(Application).where(Application.user_id == user_id)
        if status is None:
            stmt = stmt.order_by(
                Application.applied_at.desc(), Application.created_at.desc(), Application.id
            )
        else:
            stmt = stmt.where(Application.status == status).order_by(
                Application.board_position, Application.created_at, Application.id
            )
        with translate_db_errors():
            return (await self._session.scalars(stmt.limit(limit).offset(offset))).all()

    async def get_for_user(
        self, user_id: uuid.UUID, application_id: uuid.UUID
    ) -> Application | None:
        stmt = select(Application).where(
            Application.id == application_id, Application.user_id == user_id
        )
        with translate_db_errors():
            return (await self._session.scalars(stmt)).one_or_none()

    async def delete_for_user(self, user_id: uuid.UUID, application_id: uuid.UUID) -> bool:
        """Delete the application if ``user_id`` owns it (history cascades in the DB).

        Returns False when it does not exist or belongs to someone else.
        """
        application = await self.get_for_user(user_id, application_id)
        if application is None:
            return False
        await self._delete(application)
        return True

    async def next_board_position(self, user_id: uuid.UUID, status: ApplicationStatus) -> int:
        """max(board_position) + 1000 within (user_id, status), or 1000 for an empty column.

        Not race free: two concurrent inserts into the same column can read the same max
        and get the same position. That is accepted (ADR 0001): there is no unique
        constraint, the board breaks ties by created_at, and renormalization is a future
        service concern.
        """
        stmt = select(func.max(Application.board_position)).where(
            Application.user_id == user_id, Application.status == status
        )
        with translate_db_errors():
            current = await self._session.scalar(stmt)
        return (current or 0) + BOARD_POSITION_GAP

    async def find_by_job_hash(self, user_id: uuid.UUID, job_hash: str) -> Sequence[Application]:
        stmt = (
            select(Application)
            .where(Application.user_id == user_id, Application.job_hash == job_hash)
            .order_by(Application.created_at, Application.id)
        )
        with translate_db_errors():
            return (await self._session.scalars(stmt)).all()
