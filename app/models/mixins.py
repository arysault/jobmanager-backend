import uuid
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import func
from sqlalchemy.orm import Mapped, mapped_column


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4, sort_order=-10)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), sort_order=10)


class TimestampMixin(CreatedAtMixin):
    """created_at + updated_at for mutable tables.

    ``eager_defaults`` makes the server generated ``updated_at`` come back with RETURNING
    on UPDATE instead of being expired and lazily loaded later (lazy IO is not allowed
    with AsyncSession). Models that need more mapper args must merge this dict.
    """

    __mapper_args__: ClassVar[dict[str, Any]] = {"eager_defaults": True}

    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now(), sort_order=11
    )
