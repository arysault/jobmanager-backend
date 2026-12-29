"""Repository error translation and base primitives with a mocked AsyncSession (no DB)."""

import uuid
from typing import Any, ClassVar
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import (
    DataError,
    DBAPIError,
    IntegrityError,
    InterfaceError,
    InvalidRequestError,
    MissingGreenlet,
    OperationalError,
    ProgrammingError,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import exceptions as core_exceptions
from app.core.exceptions import (
    ConflictError,
    DomainValidationError,
    NotFoundError,
    ServiceUnavailableError,
)
from app.models import Application, ApplicationStatus, Resume, User
from app.repositories import health as health_repository
from app.repositories.application import ApplicationRepository
from app.repositories.application_status_history import ApplicationStatusHistoryRepository
from app.repositories.base import (
    DEFAULT_LIMIT,
    IMMUTABLE_FIELDS,
    MAX_LIMIT,
    BaseRepository,
    clamp_page,
)
from app.repositories.errors import (
    DatabaseUnavailableError,
    RepositoryConflictError,
    RepositoryValidationError,
    translate_db_errors,
)
from app.repositories.resume import ResumeRepository
from app.repositories.user import UserRepository

SECRET_SQL = "INSERT INTO users (email) VALUES ('secret@example.test')"
SECRET_PARAMS = {"email": "secret@example.test"}


class _DriverError(Exception):
    def __init__(self, constraint_name: object = None, sqlstate: object = None) -> None:
        super().__init__("driver error secret@example.test")
        if constraint_name is not None:
            self.constraint_name = constraint_name
        if sqlstate is not None:
            self.sqlstate = sqlstate


def _integrity(orig: BaseException) -> IntegrityError:
    return IntegrityError(SECRET_SQL, SECRET_PARAMS, orig)


def _assert_no_leak(err: BaseException) -> None:
    for secret in ("secret", "INSERT", "uq_", "ck_", "fk_"):
        assert secret not in str(err)


@pytest.fixture
def session() -> AsyncMock:
    return AsyncMock(spec=AsyncSession)


# --- DatabaseUnavailableError ------------------------------------------------------------


def test_database_unavailable_error_shape() -> None:
    err = DatabaseUnavailableError()
    assert isinstance(err, ServiceUnavailableError)
    assert err.status_code == 503
    assert err.code == "database_unavailable"
    assert err.message == "database unavailable"
    assert str(err) == "database unavailable"


def test_database_unavailable_error_is_reexported() -> None:
    assert DatabaseUnavailableError is core_exceptions.DatabaseUnavailableError
    assert health_repository.DatabaseUnavailableError is core_exceptions.DatabaseUnavailableError


# --- IntegrityError by SQLSTATE ----------------------------------------------------------


@pytest.mark.parametrize("sqlstate", ["23505", "23P01"])
def test_unique_and_exclusion_violations_are_conflicts(sqlstate: str) -> None:
    with pytest.raises(RepositoryConflictError) as info, translate_db_errors():
        raise _integrity(_DriverError("uq_users_email_lower", sqlstate))
    err = info.value
    assert isinstance(err, ConflictError)
    assert err.status_code == 409
    assert err.constraint == "uq_users_email_lower"
    assert isinstance(err.__cause__, IntegrityError)
    _assert_no_leak(err)


@pytest.mark.parametrize(
    ("sqlstate", "constraint"),
    [
        ("23514", "ck_applications_status"),
        ("23502", None),
        ("23503", "fk_applications_user_id_users"),
    ],
)
def test_check_not_null_fk_violations_are_validation_errors(
    sqlstate: str, constraint: str | None
) -> None:
    with pytest.raises(RepositoryValidationError) as info, translate_db_errors():
        raise _integrity(_DriverError(constraint, sqlstate))
    err = info.value
    assert isinstance(err, DomainValidationError)
    assert not isinstance(err, ConflictError)
    assert err.status_code == 422
    assert err.constraint == constraint
    assert isinstance(err.__cause__, IntegrityError)
    _assert_no_leak(err)


def test_sqlstate_and_constraint_from_wrapped_cause() -> None:
    # SQLAlchemy's asyncpg adapter wraps the asyncpg error: orig.__cause__ has the details.
    adapted = _DriverError()
    adapted.__cause__ = _DriverError("uq_resumes_user_active", "23505")
    with pytest.raises(RepositoryConflictError) as info, translate_db_errors():
        raise _integrity(adapted)
    assert info.value.constraint == "uq_resumes_user_active"


def test_orig_attributes_win_over_cause() -> None:
    adapted = _DriverError("from_orig", "23514")
    adapted.__cause__ = _DriverError("from_cause", "23505")
    with pytest.raises(RepositoryValidationError) as info, translate_db_errors():
        raise _integrity(adapted)
    assert info.value.constraint == "from_orig"


@pytest.mark.parametrize("bad_name", [None, 42, b"bytes"])
def test_conflict_without_usable_constraint_name(bad_name: object) -> None:
    with pytest.raises(RepositoryConflictError) as info, translate_db_errors():
        raise _integrity(_DriverError(bad_name, "23505"))
    assert info.value.constraint is None


@pytest.mark.parametrize("sqlstate", [None, "23000", "23001", "40001", 23505])
def test_integrity_error_with_unknown_sqlstate_is_reraised(sqlstate: object) -> None:
    original = _integrity(_DriverError("x", sqlstate))
    with pytest.raises(IntegrityError) as info, translate_db_errors():
        raise original
    assert info.value is original


def test_repository_error_defaults() -> None:
    conflict = RepositoryConflictError()
    assert conflict.constraint is None
    assert isinstance(conflict, ConflictError)
    validation = RepositoryValidationError()
    assert validation.constraint is None
    assert validation.code == "validation_error"


# --- DataError ---------------------------------------------------------------------------


def test_data_error_is_validation_error_without_details() -> None:
    exc = DataError(SECRET_SQL, SECRET_PARAMS, _DriverError(sqlstate="22001"))
    with pytest.raises(RepositoryValidationError) as info, translate_db_errors():
        raise exc
    err = info.value
    assert err.status_code == 422
    assert err.constraint is None
    assert err.__cause__ is exc
    _assert_no_leak(err)


@pytest.mark.parametrize("sqlstate", ["22001", "22003", "22P02", "22007"])
def test_generic_dbapi_error_with_data_exception_class_is_validation(sqlstate: str) -> None:
    """asyncpg's StringDataRightTruncationError arrives as a plain DBAPIError."""
    adapted = _DriverError()
    adapted.__cause__ = _DriverError(sqlstate=sqlstate)
    exc = DBAPIError(SECRET_SQL, SECRET_PARAMS, adapted)
    with pytest.raises(RepositoryValidationError) as info, translate_db_errors():
        raise exc
    assert info.value.constraint is None
    assert info.value.__cause__ is exc
    _assert_no_leak(info.value)


@pytest.mark.parametrize("sqlstate", [None, "XX000", "42601", "40001"])
def test_generic_dbapi_error_other_sqlstate_propagates(sqlstate: object) -> None:
    exc = DBAPIError(SECRET_SQL, SECRET_PARAMS, _DriverError(sqlstate=sqlstate))
    with pytest.raises(DBAPIError) as info, translate_db_errors():
        raise exc
    assert info.value is exc


# --- connectivity ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc",
    [
        OperationalError(SECRET_SQL, SECRET_PARAMS, Exception("connection refused")),
        InterfaceError(SECRET_SQL, SECRET_PARAMS, Exception("connection closed")),
        ConnectionRefusedError("refused"),
        ConnectionResetError("reset"),
        TimeoutError("timed out"),
        OSError("network unreachable"),
    ],
)
def test_connectivity_errors_become_database_unavailable(exc: Exception) -> None:
    with pytest.raises(DatabaseUnavailableError) as info, translate_db_errors():
        raise exc
    assert str(info.value) == "database unavailable"
    assert info.value.__cause__ is exc
    _assert_no_leak(info.value)


# --- everything else propagates ----------------------------------------------------------


@pytest.mark.parametrize(
    "exc",
    [
        ProgrammingError(SECRET_SQL, SECRET_PARAMS, Exception("syntax")),
        InvalidRequestError("session is in an invalid state"),
        MissingGreenlet("greenlet_spawn has not been called"),
        ValueError("x"),
        KeyError("k"),
        NotFoundError("missing"),
    ],
)
def test_other_errors_pass_through_unchanged(exc: Exception) -> None:
    with pytest.raises(type(exc)) as info, translate_db_errors():
        raise exc
    assert info.value is exc


def test_no_error_yields_normally() -> None:
    with translate_db_errors():
        value = 1
    assert value == 1


async def test_invalid_request_error_propagates_from_repository(session: AsyncMock) -> None:
    exc = InvalidRequestError("This session is in 'inactive' state")
    session.flush.side_effect = exc
    session.add = MagicMock()
    with pytest.raises(InvalidRequestError) as info:
        await UserRepository(session).add(User(email="a@b.c", name="n"))
    assert info.value is exc


# --- clamp_page --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "offset", "expected"),
    [
        (DEFAULT_LIMIT, 0, (DEFAULT_LIMIT, 0)),
        (0, 0, (1, 0)),
        (-10, -10, (1, 0)),
        (1, 5, (1, 5)),
        (MAX_LIMIT, 0, (MAX_LIMIT, 0)),
        (MAX_LIMIT + 1, 0, (MAX_LIMIT, 0)),
        (10**9, 10**9, (MAX_LIMIT, 10**9)),
    ],
)
def test_clamp_page(limit: int, offset: int, expected: tuple[int, int]) -> None:
    assert clamp_page(limit, offset) == expected


# --- ownership surface -------------------------------------------------------------------


@pytest.mark.parametrize("repo_cls", [ApplicationRepository, ResumeRepository])
@pytest.mark.parametrize("name", ["get", "list", "list_page", "delete"])
def test_user_owned_repositories_have_no_unscoped_public_methods(repo_cls: type, name: str) -> None:
    assert not hasattr(repo_cls, name)


@pytest.mark.parametrize("name", ["update", "delete", "_delete", "_get", "_list_page"])
def test_history_repository_is_append_only(name: str) -> None:
    assert not hasattr(ApplicationStatusHistoryRepository, name)


def test_user_repository_exposes_generic_lookups() -> None:
    for name in ("get", "list_page", "delete", "get_by_email"):
        assert callable(getattr(UserRepository, name))
    assert not hasattr(UserRepository, "list")


# --- update allowlist --------------------------------------------------------------------


def test_updatable_fields_never_include_immutable_columns() -> None:
    assert {"id", "user_id", "created_at", "updated_at"} == IMMUTABLE_FIELDS
    for repo_cls in (UserRepository, ApplicationRepository, ResumeRepository):
        assert not repo_cls.updatable_fields & IMMUTABLE_FIELDS
    assert UserRepository.updatable_fields == {"email", "name"}
    assert ResumeRepository.updatable_fields == {"raw_text", "content_hash"}
    assert ApplicationRepository.updatable_fields == {
        "company",
        "role",
        "job_url",
        "job_description",
        "job_hash",
        "status",
        "board_position",
        "applied_at",
        "source",
        "notes",
    }


def test_subclass_with_immutable_field_in_allowlist_is_rejected() -> None:
    with pytest.raises(TypeError, match="must not contain"):

        class _Bad(BaseRepository[User]):
            model = User
            updatable_fields: ClassVar[frozenset[str]] = frozenset({"name", "id"})


def test_subclass_with_unknown_field_in_allowlist_is_rejected() -> None:
    with pytest.raises(TypeError, match="unknown"):

        class _Bad(BaseRepository[User]):
            model = User
            updatable_fields: ClassVar[frozenset[str]] = frozenset({"applications"})


def _user() -> User:
    return User(email="a@b.c", name="n")


def _application() -> Application:
    return Application(company="c", role="r", status=ApplicationStatus.APPLIED)


def _resume() -> Resume:
    return Resume(raw_text="x", content_hash="0" * 64)


@pytest.mark.parametrize(
    ("repo_cls", "obj_factory", "field"),
    [
        *[
            (UserRepository, _user, f)
            for f in ("nope", "id", "created_at", "updated_at", "applications", "resumes")
        ],
        *[
            (ApplicationRepository, _application, f)
            for f in ("id", "user_id", "created_at", "updated_at", "status_history", "user")
        ],
        *[
            (ResumeRepository, _resume, f)
            for f in ("id", "user_id", "created_at", "updated_at", "is_active", "user")
        ],
    ],
)
async def test_update_rejects_non_allowlisted_fields(
    session: AsyncMock, repo_cls: Any, obj_factory: Any, field: str
) -> None:
    repo = repo_cls(session)
    obj = obj_factory()
    before = getattr(obj, field, None)
    with pytest.raises(ValueError, match=repr(field)):
        await repo.update(obj, **{field: "x"})
    assert getattr(obj, field, None) is before
    session.flush.assert_not_awaited()


async def test_update_validates_all_fields_before_setting_any(session: AsyncMock) -> None:
    user = User(email="a@b.c", name="before")
    with pytest.raises(ValueError, match="bogus"):
        await UserRepository(session).update(user, name="after", bogus=1)
    assert user.name == "before"
    session.flush.assert_not_awaited()


async def test_update_sets_fields_and_flushes(session: AsyncMock) -> None:
    user = User(email="a@b.c", name="before")
    result = await UserRepository(session).update(user, name="after", email="x@y.z")
    assert result is user
    assert (user.name, user.email) == ("after", "x@y.z")
    session.flush.assert_awaited_once()
    session.commit.assert_not_called()


async def test_update_with_no_fields_still_flushes(session: AsyncMock) -> None:
    await UserRepository(session).update(_user())
    session.flush.assert_awaited_once()


# --- primitives translate errors and never commit ----------------------------------------


async def test_add_flushes_without_commit(session: AsyncMock) -> None:
    user = _user()
    session.add = MagicMock()
    assert await UserRepository(session).add(user) is user
    session.add.assert_called_once_with(user)
    session.flush.assert_awaited_once()
    session.commit.assert_not_called()


async def test_add_integrity_error_on_flush_is_conflict(session: AsyncMock) -> None:
    session.add = MagicMock()
    session.flush.side_effect = _integrity(_DriverError("uq_users_email_lower", "23505"))
    with pytest.raises(RepositoryConflictError) as info:
        await UserRepository(session).add(_user())
    assert info.value.constraint == "uq_users_email_lower"


async def test_get_operational_error_is_unavailable(session: AsyncMock) -> None:
    session.get.side_effect = OperationalError(SECRET_SQL, SECRET_PARAMS, Exception("down"))
    with pytest.raises(DatabaseUnavailableError):
        await UserRepository(session).get(uuid.uuid4())


async def test_list_page_os_error_is_unavailable(session: AsyncMock) -> None:
    session.scalars.side_effect = ConnectionResetError("reset")
    with pytest.raises(DatabaseUnavailableError):
        await UserRepository(session).list_page()


async def test_delete_flushes_and_translates(session: AsyncMock) -> None:
    user = _user()
    await UserRepository(session).delete(user)
    session.delete.assert_awaited_once_with(user)
    session.flush.assert_awaited_once()

    session.flush.side_effect = _integrity(_DriverError("fk", "23503"))
    with pytest.raises(RepositoryValidationError):
        await UserRepository(session).delete(user)


def _scalars_returning(session: AsyncMock, *, one: object = None, many: list[object]) -> None:
    result = MagicMock()
    result.one_or_none.return_value = one
    result.all.return_value = many
    session.scalars.return_value = result


@pytest.mark.parametrize("repo_cls", [ApplicationRepository, ResumeRepository])
async def test_delete_for_user_not_owned_returns_false(session: AsyncMock, repo_cls: Any) -> None:
    _scalars_returning(session, one=None, many=[])
    assert await repo_cls(session).delete_for_user(uuid.uuid4(), uuid.uuid4()) is False
    session.delete.assert_not_awaited()
    session.flush.assert_not_awaited()


@pytest.mark.parametrize(
    ("repo_cls", "obj_factory"),
    [(ApplicationRepository, _application), (ResumeRepository, _resume)],
)
async def test_delete_for_user_owned_deletes(
    session: AsyncMock, repo_cls: Any, obj_factory: Any
) -> None:
    obj = obj_factory()
    _scalars_returning(session, one=obj, many=[])
    assert await repo_cls(session).delete_for_user(uuid.uuid4(), uuid.uuid4()) is True
    session.delete.assert_awaited_once_with(obj)
    session.flush.assert_awaited_once()


@pytest.mark.parametrize(
    "call",
    [
        lambda s: UserRepository(s).get_by_email("a@b.c"),
        lambda s: ApplicationRepository(s).list_for_user(uuid.uuid4()),
        lambda s: ApplicationRepository(s).list_for_user(
            uuid.uuid4(), status=ApplicationStatus.OFFER
        ),
        lambda s: ApplicationRepository(s).get_for_user(uuid.uuid4(), uuid.uuid4()),
        lambda s: ApplicationRepository(s).delete_for_user(uuid.uuid4(), uuid.uuid4()),
        lambda s: ApplicationRepository(s).find_by_job_hash(uuid.uuid4(), "0" * 64),
        lambda s: ApplicationStatusHistoryRepository(s).list_for_application(
            uuid.uuid4(), uuid.uuid4()
        ),
        lambda s: ApplicationStatusHistoryRepository(s).add(
            uuid.uuid4(), uuid.uuid4(), None, ApplicationStatus.APPLIED
        ),
        lambda s: ResumeRepository(s).list_for_user(uuid.uuid4()),
        lambda s: ResumeRepository(s).get_for_user(uuid.uuid4(), uuid.uuid4()),
        lambda s: ResumeRepository(s).delete_for_user(uuid.uuid4(), uuid.uuid4()),
        lambda s: ResumeRepository(s).get_active(uuid.uuid4()),
        lambda s: ResumeRepository(s).get_by_content_hash(uuid.uuid4(), "0" * 64),
        lambda s: ResumeRepository(s).set_active(uuid.uuid4(), uuid.uuid4()),
    ],
)
async def test_query_methods_translate_driver_errors(session: AsyncMock, call: Any) -> None:
    session.scalars.side_effect = OperationalError("SELECT", {}, Exception("down"))
    session.scalar.side_effect = OperationalError("SELECT", {}, Exception("down"))
    with pytest.raises(DatabaseUnavailableError):
        await call(session)


async def test_next_board_position_translates_errors(session: AsyncMock) -> None:
    session.scalar.side_effect = OSError("down")
    with pytest.raises(DatabaseUnavailableError):
        await ApplicationRepository(session).next_board_position(
            uuid.uuid4(), ApplicationStatus.APPLIED
        )


# --- history add -------------------------------------------------------------------------


async def test_history_add_not_owned_returns_none(session: AsyncMock) -> None:
    session.add = MagicMock()
    session.scalar.return_value = None
    result = await ApplicationStatusHistoryRepository(session).add(
        uuid.uuid4(), uuid.uuid4(), None, ApplicationStatus.APPLIED
    )
    assert result is None
    session.add.assert_not_called()
    session.flush.assert_not_awaited()


# --- set_active --------------------------------------------------------------------------


async def test_set_active_not_owned_returns_none(session: AsyncMock) -> None:
    _scalars_returning(session, one=None, many=[])
    assert await ResumeRepository(session).set_active(uuid.uuid4(), uuid.uuid4()) is None
    session.flush.assert_not_awaited()
    session.execute.assert_not_awaited()


async def test_set_active_deactivate_failure_translated(session: AsyncMock) -> None:
    target = Resume(raw_text="x", content_hash="0" * 64, is_active=False)
    other = Resume(raw_text="y", content_hash="1" * 64, is_active=True)
    _scalars_returning(session, one=target, many=[other])
    session.flush.side_effect = _integrity(_DriverError("uq_resumes_user_active", "23505"))
    with pytest.raises(RepositoryConflictError) as info:
        await ResumeRepository(session).set_active(uuid.uuid4(), uuid.uuid4())
    assert info.value.constraint == "uq_resumes_user_active"
    # The target is only activated after the others were flushed successfully.
    assert target.is_active is False
    session.flush.assert_awaited_once()
    session.commit.assert_not_called()


async def test_set_active_flushes_deactivation_before_activation(session: AsyncMock) -> None:
    target = Resume(raw_text="x", content_hash="0" * 64, is_active=False)
    other = Resume(raw_text="y", content_hash="1" * 64, is_active=True)
    _scalars_returning(session, one=target, many=[other])
    states: list[tuple[bool, bool]] = []

    async def record() -> None:
        states.append((other.is_active, target.is_active))

    session.flush.side_effect = record
    assert await ResumeRepository(session).set_active(uuid.uuid4(), uuid.uuid4()) is target
    assert states == [(False, False), (False, True)]
    session.execute.assert_not_awaited()  # no bulk UPDATE


async def test_set_active_already_active_does_not_flush(session: AsyncMock) -> None:
    target = Resume(raw_text="x", content_hash="0" * 64, is_active=True)
    _scalars_returning(session, one=target, many=[])
    assert await ResumeRepository(session).set_active(uuid.uuid4(), uuid.uuid4()) is target
    session.flush.assert_not_awaited()
