import asyncio
import logging

from app import __version__
from app.core.exceptions import ServiceUnavailableError
from app.repositories.health import DatabaseUnavailableError, HealthRepository
from app.schemas.health import HealthRead

PING_TIMEOUT_SECONDS = 2.0
logger = logging.getLogger(__name__)


class HealthService:
    def __init__(
        self, repository: HealthRepository, timeout_seconds: float = PING_TIMEOUT_SECONDS
    ) -> None:
        self._repository = repository
        self._timeout = timeout_seconds

    async def check(self) -> HealthRead:
        try:
            async with asyncio.timeout(self._timeout):
                await self._repository.ping()
        except (DatabaseUnavailableError, TimeoutError) as exc:
            logger.warning("database health check failed: %s", type(exc).__name__)
            raise ServiceUnavailableError("database unavailable") from exc
        return HealthRead(status="ok", database="ok", version=__version__)
