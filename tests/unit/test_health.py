import asyncio
import logging
from collections.abc import AsyncGenerator, Sequence
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.routing import BaseRoute

from app.api import health
from app.core.exceptions import ServiceUnavailableError
from app.db.session import get_session
from app.main import create_app
from app.repositories.health import DatabaseUnavailableError, HealthRepository
from app.services.health import HealthService


async def test_ready_ok(client: AsyncClient, fake_session: AsyncMock) -> None:
    response = await client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["version"]
    fake_session.execute.assert_awaited_once()


async def test_ready_database_down(client: AsyncClient, fake_session: AsyncMock) -> None:
    fake_session.execute.side_effect = OperationalError("SELECT 1", {}, Exception("down"))
    response = await client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "service_unavailable", "message": "database unavailable"}
    }


async def test_ready_database_down_does_not_leak_details(
    client: AsyncClient, fake_session: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    fake_session.execute.side_effect = OperationalError(
        "SELECT 1", {}, Exception("host=secret-db user=admin")
    )
    with caplog.at_level(logging.WARNING):
        response = await client.get("/health/ready")
    assert response.status_code == 503
    assert response.headers["content-type"] == "application/json"
    assert set(response.json()["error"]) == {"code", "message"}
    for secret in ("secret-db", "admin", "OperationalError", "SELECT 1", "version"):
        assert secret not in response.text
    assert "secret-db" not in caplog.text
    assert "DatabaseUnavailableError" in caplog.text


async def test_ready_os_error_is_unavailable(client: AsyncClient, fake_session: AsyncMock) -> None:
    fake_session.execute.side_effect = ConnectionRefusedError("nope")
    assert (await client.get("/health/ready")).status_code == 503


async def test_repository_translates_sqlalchemy_errors(fake_session: AsyncMock) -> None:
    fake_session.execute.side_effect = OperationalError("SELECT 1", {}, Exception("x"))
    with pytest.raises(DatabaseUnavailableError):
        await HealthRepository(fake_session).ping()


async def test_ready_service_times_out() -> None:
    repo = AsyncMock(spec=HealthRepository)

    async def slow() -> None:
        await asyncio.sleep(5)

    repo.ping.side_effect = slow
    with pytest.raises(ServiceUnavailableError):
        await HealthService(repo, timeout_seconds=0.01).check()


async def test_ready_cors_allows_configured_origin(client: AsyncClient) -> None:
    response = await client.get("/health/ready", headers={"Origin": "http://localhost:5173"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


# ------------------------------------------------------------------------------- liveness


async def test_live_ok(client: AsyncClient) -> None:
    response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_live_never_requests_a_session(app: FastAPI) -> None:
    async def _forbidden() -> AsyncGenerator[AsyncSession]:
        pytest.fail("liveness must not request a DB session")
        yield  # pragma: no cover

    app.dependency_overrides[get_session] = _forbidden
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=True), base_url="http://test"
        ) as c:
            response = await c.get("/health/live")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_live_ok_when_database_down(client: AsyncClient, fake_session: AsyncMock) -> None:
    fake_session.execute.side_effect = OperationalError("SELECT 1", {}, Exception("down"))
    response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    fake_session.execute.assert_not_awaited()


async def test_live_does_not_need_app_state() -> None:
    """Liveness answers with no engine or session factory on app.state.

    ASGITransport does not run the lifespan, so app.state stays empty here.
    """
    app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=True), base_url="http://test"
    ) as c:
        response = await c.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert not hasattr(app.state, "engine")
    assert not hasattr(app.state, "session_factory")


async def test_live_cors_allows_configured_origin(client: AsyncClient) -> None:
    response = await client.get("/health/live", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


async def test_live_cors_other_origin_not_reflected(client: AsyncClient) -> None:
    response = await client.get("/health/live", headers={"Origin": "https://evil.example.com"})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


async def test_live_ignores_query_params(client: AsyncClient) -> None:
    response = await client.get("/health/live", params={"verbose": "1", "x": "日本語"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def _find_api_routes(
    routes: Sequence[BaseRoute], path: str, prefix: str = "", inherited: tuple[Any, ...] = ()
) -> list[tuple[APIRoute, tuple[Any, ...]]]:
    """Find APIRoutes by full path, with dependencies inherited from include_router().

    FastAPI 0.165 wraps included routers in ``_IncludedRouter`` (not flattened into
    ``app.routes``), exposing the private ``original_router`` / ``include_context``
    attributes, so recurse into them; older versions expose flattened APIRoutes directly.
    This relies on private internals but fails closed: if they change, no route is
    found and the test fails. The public-API assertions in the test back it up.
    """
    found: list[tuple[APIRoute, tuple[Any, ...]]] = []
    for route in routes:
        included = getattr(route, "original_router", None)
        if included is not None:
            ctx = route.include_context  # type: ignore[attr-defined]
            found += _find_api_routes(
                included.routes,
                path,
                prefix + ctx.prefix,
                (*inherited, *ctx.dependencies),
            )
        elif isinstance(route, APIRoute) and prefix + route.path == path:
            found.append((route, inherited))
    return found


def test_live_route_has_no_dependencies(app: FastAPI) -> None:
    matches = _find_api_routes(app.routes, "/health/live")
    assert len(matches) == 1
    route, inherited = matches[0]
    assert route.dependant.dependencies == []
    assert route.dependencies == []
    assert inherited == ()
    assert app.router.dependencies == []

    # Public-API checks on the router module itself, independent of FastAPI internals.
    assert health.router.dependencies == []
    live = [r for r in health.router.routes if isinstance(r, APIRoute) and r.path == "/health/live"]
    assert len(live) == 1
    assert live[0].dependant.dependencies == []


@pytest.mark.parametrize(
    "path",
    ["/health", "/health/", "/api/v1/health", "/api/v1/health/live", "/api/v1/health/ready"],
)
async def test_versioned_health_paths_are_gone(client: AsyncClient, path: str) -> None:
    response = await client.get(path)
    assert response.status_code == 404
    assert response.json() == {"error": {"code": "not_found", "message": "Not Found"}}


async def test_live_wrong_method_returns_405(client: AsyncClient) -> None:
    response = await client.post("/health/live")
    assert response.status_code == 405
    assert response.json() == {
        "error": {"code": "method_not_allowed", "message": "Method Not Allowed"}
    }
