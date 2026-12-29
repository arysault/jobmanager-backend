"""ORM models. Import every model here so Alembic autogenerate sees them."""

from app.models.application import Application
from app.models.application_status_history import ApplicationStatusHistory
from app.models.enums import ApplicationStatus
from app.models.resume import Resume
from app.models.user import User

__all__ = [
    "Application",
    "ApplicationStatus",
    "ApplicationStatusHistory",
    "Resume",
    "User",
]
