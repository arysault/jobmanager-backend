import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ApplicationStatus, status_enum
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.application import Application


class ApplicationStatusHistory(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Append-only log of status changes, written by the service layer (ADR 0001)."""

    __tablename__ = "application_status_history"
    __table_args__ = (
        Index("ix_application_status_history_app_changed_at", "application_id", "changed_at"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE")
    )
    from_status: Mapped[ApplicationStatus | None] = mapped_column(status_enum("from_status"))
    to_status: Mapped[ApplicationStatus] = mapped_column(status_enum("to_status"))
    # clock_timestamp(), not now(): several changes in one transaction get distinct,
    # ordered times (now() is frozen at transaction start).
    changed_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())

    application: Mapped["Application"] = relationship(back_populates="status_history", lazy="raise")
