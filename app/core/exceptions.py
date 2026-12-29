import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class ErrorItem(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: list[ErrorItem] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class DomainError(Exception):
    """Base class for domain errors raised by services."""

    status_code: int = 500
    code: str = "internal_error"

    def __init__(self, message: str = "") -> None:
        self.message = message or self.code.replace("_", " ")
        super().__init__(self.message)


class NotFoundError(DomainError):
    status_code = 404
    code = "not_found"


class ConflictError(DomainError):
    status_code = 409
    code = "conflict"


class DomainValidationError(DomainError):
    status_code = 422
    code = "validation_error"


class ServiceUnavailableError(DomainError):
    status_code = 503
    code = "service_unavailable"


class DatabaseUnavailableError(ServiceUnavailableError):
    """The database cannot be reached (connection, network or timeout failure).

    The message is fixed: driver errors carry hosts, SQL and bound parameters.
    """

    code = "database_unavailable"

    def __init__(self) -> None:
        super().__init__("database unavailable")


def _response(
    status_code: int, detail: ErrorDetail, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = ErrorResponse(error=detail).model_dump(exclude_none=True)
    return JSONResponse(status_code=status_code, content=body, headers=headers)


def _http_code(status_code: int) -> str:
    if 400 <= status_code < 500:
        try:
            return (
                HTTPStatus(status_code)
                .phrase.lower()
                .replace(" ", "_")
                .replace("-", "_")
                .replace("'", "")
            )
        except ValueError:
            pass
    return "http_error"


async def domain_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):  # pragma: no cover - guarded by registration
        raise exc
    return _response(exc.status_code, ErrorDetail(code=exc.code, message=exc.message))


async def http_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):  # pragma: no cover
        raise exc
    detail = ErrorDetail(code=_http_code(exc.status_code), message=str(exc.detail))
    headers = dict(exc.headers) if exc.headers else None
    return _response(exc.status_code, detail, headers=headers)


async def validation_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):  # pragma: no cover
        raise exc
    items = [
        ErrorItem(
            loc=[p if isinstance(p, int) else str(p) for p in e["loc"]],
            msg=e["msg"],
            type=e["type"],
        )
        for e in exc.errors()
    ]
    detail = ErrorDetail(
        code="validation_error", message="request validation failed", details=items
    )
    return _response(422, detail)


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Known limitation: Starlette's ServerErrorMiddleware runs this handler outside
    # CORSMiddleware (so 500s lack CORS headers) and re-raises afterwards, so uvicorn
    # also logs the exception. Accepted for now.
    # We deliberately log no traceback and no exception text: DBAPIError messages
    # include SQL and bound parameters. Only the exception type and the route are kept.
    logger.error(
        "unhandled error %s on %s %s", type(exc).__name__, request.method, request.url.path
    )
    return _response(500, ErrorDetail(code="internal_error", message="internal server error"))


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
