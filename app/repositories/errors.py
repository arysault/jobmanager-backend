"""Repository-level error translation shared by every repository.

Mapping (by PostgreSQL SQLSTATE where relevant):

- 23505 unique / 23P01 exclusion -> RepositoryConflictError (409)
- 23514 check / 23502 not null / 23503 foreign key -> RepositoryValidationError (422)
- DataError, or SQLSTATE class 22 (data exception: value too long, out of range, bad
  format) -> RepositoryValidationError (422). SQLAlchemy's asyncpg adapter raises a plain
  DBAPIError, not DataError, for e.g. StringDataRightTruncationError (22001), so the
  SQLSTATE class is checked too.
- OperationalError, InterfaceError, OSError (incl. TimeoutError) -> DatabaseUnavailableError
- Anything else (IntegrityError with another SQLSTATE, ProgrammingError,
  InvalidRequestError, MissingGreenlet, ...) propagates unchanged: those are bugs, not
  client or infrastructure problems.

Messages never include SQL, bound parameters or constraint names.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import DataError, DBAPIError, InterfaceError, OperationalError

from app.core.exceptions import ConflictError, DatabaseUnavailableError, DomainValidationError

__all__ = [
    "CONFLICT_SQLSTATES",
    "DATA_EXCEPTION_CLASS",
    "VALIDATION_SQLSTATES",
    "DatabaseUnavailableError",
    "RepositoryConflictError",
    "RepositoryValidationError",
    "translate_db_errors",
]

CONFLICT_SQLSTATES = frozenset({"23505", "23P01"})
VALIDATION_SQLSTATES = frozenset({"23514", "23502", "23503"})
DATA_EXCEPTION_CLASS = "22"


class RepositoryConflictError(ConflictError):
    """ConflictError raised on a unique or exclusion violation.

    ``constraint`` carries the violated constraint name when the driver reports it, so
    services can tell e.g. a duplicate resume from a second active resume. It is never
    put in the message, which may reach API clients.
    """

    def __init__(self, message: str = "", constraint: str | None = None) -> None:
        super().__init__(message)
        self.constraint = constraint


class RepositoryValidationError(DomainValidationError):
    """DomainValidationError raised when the database rejects a value.

    Covers CHECK, NOT NULL and foreign key violations and DataError (e.g. a string longer
    than its column). ``constraint`` is set when the driver reports one.
    """

    def __init__(self, message: str = "", constraint: str | None = None) -> None:
        super().__init__(message)
        self.constraint = constraint


def _driver_attr(exc: DBAPIError, name: str) -> str | None:
    # asyncpg errors expose constraint_name / sqlstate; SQLAlchemy's adapter wraps them
    # (exc.orig, then orig.__cause__ is the raw asyncpg error).
    for candidate in (exc.orig, getattr(exc.orig, "__cause__", None)):
        value = getattr(candidate, name, None)
        if isinstance(value, str):
            return value
    return None


@contextmanager
def translate_db_errors() -> Iterator[None]:
    """Translate driver errors into domain errors (see the module docstring)."""
    try:
        yield
    except DBAPIError as exc:
        sqlstate = _driver_attr(exc, "sqlstate") or ""
        if sqlstate in CONFLICT_SQLSTATES:
            raise RepositoryConflictError(
                "resource conflicts with an existing record",
                constraint=_driver_attr(exc, "constraint_name"),
            ) from exc
        if sqlstate in VALIDATION_SQLSTATES:
            raise RepositoryValidationError(
                "value rejected by a database constraint",
                constraint=_driver_attr(exc, "constraint_name"),
            ) from exc
        if isinstance(exc, DataError) or sqlstate.startswith(DATA_EXCEPTION_CLASS):
            raise RepositoryValidationError("invalid value for a database column") from exc
        if isinstance(exc, (OperationalError, InterfaceError)):
            raise DatabaseUnavailableError() from exc
        raise
    except OSError as exc:
        raise DatabaseUnavailableError() from exc
