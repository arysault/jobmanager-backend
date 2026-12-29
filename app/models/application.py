import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CHAR, CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.hashing import HASH_LENGTH, HASH_PATTERN
from app.db.base import Base
from app.models.enums import ApplicationStatus, status_enum
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.application_status_history import ApplicationStatusHistory
    from app.models.user import User

COMPANY_MAX_LENGTH = 200
ROLE_MAX_LENGTH = 200
JOB_URL_MAX_LENGTH = 2048
JOB_DESCRIPTION_MAX_LENGTH = 50_000
SOURCE_MAX_LENGTH = 50
NOTES_MAX_LENGTH = 10_000


class Application(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint(
            f"char_length(job_description) <= {JOB_DESCRIPTION_MAX_LENGTH}",
            name="job_description_length",
        ),
        CheckConstraint(f"char_length(notes) <= {NOTES_MAX_LENGTH}", name="notes_length"),
        CheckConstraint(f"job_hash IS NULL OR job_hash ~ '{HASH_PATTERN}'", name="job_hash_format"),
        Index("ix_applications_user_status_position", "user_id", "status", "board_position"),
        Index("ix_applications_user_job_hash", "user_id", "job_hash"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    company: Mapped[str] = mapped_column(String(COMPANY_MAX_LENGTH))
    role: Mapped[str] = mapped_column(String(ROLE_MAX_LENGTH))
    job_url: Mapped[str | None] = mapped_column(String(JOB_URL_MAX_LENGTH))
    job_description: Mapped[str | None] = mapped_column(Text)
    job_hash: Mapped[str | None] = mapped_column(CHAR(HASH_LENGTH))
    status: Mapped[ApplicationStatus] = mapped_column(status_enum("status"))
    board_position: Mapped[int]
    applied_at: Mapped[datetime | None]
    source: Mapped[str | None] = mapped_column(String(SOURCE_MAX_LENGTH))
    notes: Mapped[str | None] = mapped_column(Text)

    user: Mapped["User"] = relationship(back_populates="applications", lazy="raise")
    status_history: Mapped[list["ApplicationStatusHistory"]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
        # Same tie-breakers as ApplicationStatusHistoryRepository.list_for_application.
        order_by=(
            "[ApplicationStatusHistory.changed_at, ApplicationStatusHistory.created_at,"
            " ApplicationStatusHistory.id]"
        ),
    )


Index(
    "ix_applications_user_applied_at",
    Application.user_id,
    Application.applied_at.desc(),
)
