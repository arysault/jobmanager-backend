import asyncio
import logging
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import OperationalError

from app.core.exceptions import ServiceUnavailableError
from app.repositories.health import DatabaseUnavailableError, HealthRepository
from app.services.health import HealthService


async def test_health_ok(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["version"]


async def test_health_database_down(client: AsyncClient, fake_session: AsyncMock) -> None:
    fake_session.execute.side_effect = OperationalError("SELECT 1", {}, Exception("down"))
    response = await client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "service_unavailable", "message": "database unavailable"}
    }


async def test_health_database_down_does_not_leak_details(
    client: AsyncClient, fake_session: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    fake_session.execute.side_effect = OperationalError(
        "SELECT 1", {}, Exception("host=secret-db user=admin")
    )
    with caplog.at_level(logging.WARNING):
        await client.get("/api/v1/health")
    assert "secret-db" not in caplog.text
    assert "DatabaseUnavailableError" in caplog.text


async def test_health_os_error_is_unavailable(client: AsyncClient, fake_session: AsyncMock) -> None:
    fake_session.execute.side_effect = ConnectionRefusedError("nope")
    assert (await client.get("/api/v1/health")).status_code == 503


async def test_repository_translates_sqlalchemy_errors(fake_session: AsyncMock) -> None:
    fake_session.execute.side_effect = OperationalError("SELECT 1", {}, Exception("x"))
    with pytest.raises(DatabaseUnavailableError):
        await HealthRepository(fake_session).ping()


async def test_health_service_times_out() -> None:
    repo = AsyncMock(spec=HealthRepository)

    async def slow() -> None:
        await asyncio.sleep(5)

    repo.ping.side_effect = slow
    with pytest.raises(ServiceUnavailableError):
        await HealthService(repo, timeout_seconds=0.01).check()


async def test_cors_allows_configured_origin(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
