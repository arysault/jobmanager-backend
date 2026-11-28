import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.exceptions import (
    ConflictError,
    DomainError,
    DomainValidationError,
    NotFoundError,
    ServiceUnavailableError,
    register_exception_handlers,
)

CASES: list[tuple[type[DomainError], int, str]] = [
    (NotFoundError, 404, "not_found"),
    (ConflictError, 409, "conflict"),
    (DomainValidationError, 422, "validation_error"),
    (ServiceUnavailableError, 503, "service_unavailable"),
    (DomainError, 500, "internal_error"),
]


@pytest.mark.parametrize(("exc_cls", "status", "code"), CASES)
async def test_domain_errors_are_mapped(exc_cls: type[DomainError], status: int, code: str) -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise exc_cls("custom message")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/boom")
    assert response.status_code == status
    assert response.json() == {"error": {"code": code, "message": "custom message"}}


def test_default_message() -> None:
    assert NotFoundError().message == "not found"
