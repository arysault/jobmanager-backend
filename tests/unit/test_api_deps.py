from unittest.mock import AsyncMock

from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps as shared_deps
from app.api.v1 import deps as v1_deps
from app.services.health import HealthService


def test_v1_deps_reexports_shared_session_dependency() -> None:
    assert v1_deps.SessionDep is shared_deps.SessionDep


async def test_get_health_service_wires_session_into_repository() -> None:
    session = AsyncMock(spec=AsyncSession)
    service = shared_deps.get_health_service(session)
    assert isinstance(service, HealthService)
    result = await service.check()
    assert result.database == "ok"
    session.execute.assert_awaited_once()
