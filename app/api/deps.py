"""Shared dependencies for routers outside the versioned API (e.g. health probes)."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.repositories.health import HealthRepository
from app.services.health import HealthService

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_health_service(session: SessionDep) -> HealthService:
    return HealthService(HealthRepository(session))


HealthServiceDep = Annotated[HealthService, Depends(get_health_service)]
