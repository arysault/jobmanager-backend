import uuid
from typing import TYPE_CHECKING

from sqlalchemy import CHAR, CheckConstraint, ForeignKey, Index, Text, UniqueConstraint, false, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.hashing import HASH_LENGTH, HASH_PATTERN
from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import User

RAW_TEXT_MAX_LENGTH = 50_000


class Resume(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "resumes"
    __table_args__ = (
        CheckConstraint(f"char_length(raw_text) <= {RAW_TEXT_MAX_LENGTH}", name="raw_text_length"),
        CheckConstraint(f"content_hash ~ '{HASH_PATTERN}'", name="content_hash_format"),
        UniqueConstraint("user_id", "content_hash", name="uq_resumes_user_content_hash"),
        # At most one active resume per user.
        Index(
            "uq_resumes_user_active",
            "user_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    raw_text: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(CHAR(HASH_LENGTH))
    is_active: Mapped[bool] = mapped_column(default=False, server_default=false())

    user: Mapped["User"] = relationship(back_populates="resumes", lazy="raise")
