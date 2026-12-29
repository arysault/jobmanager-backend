"""Repositories against real PostgreSQL. Each test runs in a rolled back transaction.

Note: inside one transaction ``now()`` is constant, so every server-generated
``created_at`` / ``updated_at`` is equal (``changed_at`` uses ``clock_timestamp()``).
Ordering tests set those values explicitly.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ConflictError, DomainValidationError
from app.core.hashing import text_hash
from app.models import Application, ApplicationStatus, ApplicationStatusHistory, Resume, User
from app.repositories.application import BOARD_POSITION_GAP, ApplicationRepository
from app.repositories.application_status_history import ApplicationStatusHistoryRepository
from app.repositories.base import MAX_LIMIT
from app.repositories.errors import RepositoryConflictError, RepositoryValidationError
from app.repositories.resume import ResumeRepository
from app.repositories.user import UserRepository

pytestmark = pytest.mark.integration

T0 = datetime(2026, 1, 1, tzinfo=UTC)


# --- helpers -----------------------------------------------------------------------------


def _email() -> str:
    return f"user-{uuid.uuid4().hex}@example.test"


async def make_user(session: AsyncSession, email: str | None = None) -> User:
    return await UserRepository(session).add(User(email=email or _email(), name="Test User"))


async def make_app(
    session: AsyncSession,
    user: User,
    *,
    status: ApplicationStatus = ApplicationStatus.APPLIED,
    board_position: int = 1000,
    applied_at: datetime | None = None,
    job_description: str | None = None,
    job_hash: str | None = None,
    company: str = "Acme",
) -> Application:
    return await ApplicationRepository(session).add(
        Application(
            user_id=user.id,
            company=company,
            role="Engineer",
            status=status,
            board_position=board_position,
            applied_at=applied_at,
            job_description=job_description,
            job_hash=job_hash,
        )
    )


async def make_resume(
    session: AsyncSession,
    user: User,
    raw_text: str | None = None,
    *,
    is_active: bool = False,
    created_at: datetime | None = None,
) -> Resume:
    raw = raw_text if raw_text is not None else f"resume {uuid.uuid4().hex}"
    resume = Resume(user_id=user.id, raw_text=raw, content_hash=text_hash(raw), is_active=is_active)
    if created_at is not None:
        resume.created_at = created_at
    return await ResumeRepository(session).add(resume)


async def add_history(
    session: AsyncSession,
    app: Application,
    to_status: ApplicationStatus = ApplicationStatus.APPLIED,
    *,
    from_status: ApplicationStatus | None = None,
    changed_at: datetime | None = None,
) -> ApplicationStatusHistory:
    row = await ApplicationStatusHistoryRepository(session).add(
        app.user_id, app.id, from_status, to_status, changed_at
    )
    assert row is not None
    return row


async def count(session: AsyncSession, model: type, **where: object) -> int:
    stmt = select(func.count()).select_from(model)
    for key, value in where.items():
        stmt = stmt.where(getattr(model, key) == value)
    return int(await session.scalar(stmt) or 0)


# --- base repository ---------------------------------------------------------------------


async def test_base_crud_roundtrip(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    user = await repo.add(User(email=_email(), name="Ana"))
    assert isinstance(user.id, uuid.UUID)
    assert await repo.get(user.id) is user

    updated = await repo.update(user, name="Ana Maria")
    assert updated.name == "Ana Maria"
    user_id = user.id
    db_session.expire_all()
    fetched = await repo.get(user_id)
    assert fetched is not None
    assert fetched.name == "Ana Maria"

    await repo.delete(fetched)
    db_session.expunge_all()
    assert await repo.get(user_id) is None


async def test_base_get_unknown_returns_none(db_session: AsyncSession) -> None:
    assert await UserRepository(db_session).get(uuid.uuid4()) is None


async def test_base_update_rejects_unknown_column_and_pk(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    user = await make_user(db_session)
    original_id = user.id
    with pytest.raises(ValueError, match="nope"):
        await repo.update(user, nope=1)
    with pytest.raises(ValueError, match="'id'"):
        await repo.update(user, id=uuid.uuid4())
    with pytest.raises(ValueError, match="created_at"):
        await repo.update(user, created_at=T0)
    with pytest.raises(ValueError, match="applications"):
        await repo.update(user, applications=[])
    # Validation happens before any field is set.
    with pytest.raises(ValueError, match="nope"):
        await repo.update(user, name="changed", nope=1)
    assert user.name == "Test User"
    assert user.id == original_id


async def test_base_list_ordered_by_pk_and_paginated(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    for _ in range(5):
        await make_user(db_session)
    everything = list(await repo.list_page(limit=MAX_LIMIT))
    ids = [u.id for u in everything]
    assert ids == sorted(ids)

    page1 = await repo.list_page(limit=2, offset=0)
    page2 = await repo.list_page(limit=2, offset=2)
    assert [u.id for u in page1] == ids[:2]
    assert [u.id for u in page2] == ids[2:4]
    assert list(await repo.list_page(limit=2, offset=10_000)) == []


async def test_base_list_clamps_limit_and_offset(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    db_session.add_all([User(email=_email(), name="Bulk") for _ in range(MAX_LIMIT + 1)])
    await db_session.flush()

    assert len(await repo.list_page(limit=10_000)) == MAX_LIMIT
    assert len(await repo.list_page(limit=0)) == 1
    assert len(await repo.list_page(limit=-5)) == 1
    first = await repo.list_page(limit=3)
    assert [u.id for u in await repo.list_page(limit=3, offset=-10)] == [u.id for u in first]
    assert len(await repo.list_page()) == 50


# --- users -------------------------------------------------------------------------------


async def test_get_by_email_is_case_insensitive(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    email = f"Mixed.Case-{uuid.uuid4().hex}@Example.TEST"
    user = await make_user(db_session, email)
    assert await repo.get_by_email(email.lower()) is user
    assert await repo.get_by_email(email.upper()) is user
    assert await repo.get_by_email(f"missing-{uuid.uuid4().hex}@example.test") is None


async def test_duplicate_email_case_insensitive_conflict(db_session: AsyncSession) -> None:
    email = f"dup-{uuid.uuid4().hex}@example.test"
    await make_user(db_session, email)
    with pytest.raises(RepositoryConflictError) as info:
        async with db_session.begin_nested():
            await make_user(db_session, email.upper())
    assert isinstance(info.value, ConflictError)
    assert info.value.constraint == "uq_users_email_lower"
    # The message never leaks SQL or parameters.
    assert email not in str(info.value)
    assert "INSERT" not in str(info.value)


async def test_user_unicode_and_max_length_email(db_session: AsyncSession) -> None:
    suffix = "@example.test"
    prefix = uuid.uuid4().hex
    email = prefix + "a" * (320 - len(prefix) - len(suffix)) + suffix
    assert len(email) == 320
    user = await make_user(db_session, email)
    user2 = await UserRepository(db_session).add(User(email=_email(), name="Zoë 日本語 🚀"))
    ids = (user.id, user2.id)
    db_session.expunge_all()
    stored = await UserRepository(db_session).get(ids[0])
    assert stored is not None
    assert stored.email == email
    fetched = await UserRepository(db_session).get(ids[1])
    assert fetched is not None
    assert fetched.name == "Zoë 日本語 🚀"


async def test_over_length_string_is_a_validation_error(db_session: AsyncSession) -> None:
    """DataError (StringDataRightTruncationError) -> 422, never a 503 or a leak."""
    email = "a" * 321
    with pytest.raises(RepositoryValidationError) as info:
        async with db_session.begin_nested():
            await make_user(db_session, email)
    assert isinstance(info.value, DomainValidationError)
    assert info.value.status_code == 422
    assert email not in str(info.value)
    assert "INSERT" not in str(info.value)


# --- timestamps --------------------------------------------------------------------------


async def test_timestamps_are_timezone_aware_utc(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    app = await make_app(db_session, user)
    resume = await make_resume(db_session, user)
    history = await add_history(db_session, app)
    for value in (
        user.created_at,
        user.updated_at,
        app.created_at,
        app.updated_at,
        resume.created_at,
        resume.updated_at,
        history.created_at,
        history.changed_at,
    ):
        assert value.tzinfo is not None
        assert value.utcoffset() == timedelta(0)


@pytest.mark.parametrize("kind", ["user", "application", "resume"])
async def test_updated_at_changes_on_update(db_session: AsyncSession, kind: str) -> None:
    user = await make_user(db_session)
    obj: User | Application | Resume
    repo: UserRepository | ApplicationRepository | ResumeRepository
    if kind == "user":
        obj, repo, table, field, value = user, UserRepository(db_session), "users", "name", "N"
    elif kind == "application":
        obj = await make_app(db_session, user)
        repo, table, field, value = ApplicationRepository(db_session), "applications", "notes", "n"
    else:
        obj = await make_resume(db_session, user)
        repo, table, field, value = ResumeRepository(db_session), "resumes", "raw_text", "new"

    # now() is frozen inside the test transaction, so age the row first.
    await db_session.execute(
        text(f"UPDATE {table} SET updated_at = updated_at - interval '1 day' WHERE id = :id"),
        {"id": obj.id},
    )
    await db_session.refresh(obj)
    old = obj.updated_at
    await repo.update(obj, **{field: value})  # type: ignore[arg-type]
    # eager_defaults fetched the new value with RETURNING: no lazy load needed.
    assert obj.updated_at > old
    assert obj.updated_at.tzinfo is not None


# --- applications ------------------------------------------------------------------------


async def test_application_defaults_and_unicode(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    app = await make_app(db_session, user, company="Société Générale 日本 🚀")
    app_id = app.id
    db_session.expunge_all()
    fetched = await ApplicationRepository(db_session).get_for_user(user.id, app_id)
    assert fetched is not None
    assert fetched.company == "Société Générale 日本 🚀"
    assert fetched.status is ApplicationStatus.APPLIED
    assert fetched.job_url is None
    assert fetched.applied_at is None


async def test_get_for_user_scoped(db_session: AsyncSession) -> None:
    owner, other = await make_user(db_session), await make_user(db_session)
    app = await make_app(db_session, owner)
    repo = ApplicationRepository(db_session)
    assert await repo.get_for_user(owner.id, app.id) is app
    assert await repo.get_for_user(other.id, app.id) is None
    assert await repo.get_for_user(owner.id, uuid.uuid4()) is None


async def test_list_for_user_without_status_orders_by_applied_at_desc(
    db_session: AsyncSession,
) -> None:
    user, other = await make_user(db_session), await make_user(db_session)
    old = await make_app(db_session, user, applied_at=T0)
    new = await make_app(db_session, user, applied_at=T0 + timedelta(days=2))
    mid = await make_app(
        db_session, user, applied_at=T0 + timedelta(days=1), status=ApplicationStatus.OFFER
    )
    unknown = await make_app(db_session, user, applied_at=None)
    await make_app(db_session, other, applied_at=T0 + timedelta(days=9))

    result = await ApplicationRepository(db_session).list_for_user(user.id)
    # DESC puts NULL applied_at first (matches the (user_id, applied_at DESC) index).
    assert [a.id for a in result] == [unknown.id, new.id, mid.id, old.id]


async def test_list_for_user_with_status_orders_by_board_position(
    db_session: AsyncSession,
) -> None:
    user, other = await make_user(db_session), await make_user(db_session)
    third = await make_app(
        db_session, user, status=ApplicationStatus.INTERVIEW, board_position=3000
    )
    first = await make_app(db_session, user, status=ApplicationStatus.INTERVIEW, board_position=500)
    second = await make_app(
        db_session, user, status=ApplicationStatus.INTERVIEW, board_position=2000
    )
    await make_app(db_session, user, status=ApplicationStatus.APPLIED, board_position=1)
    await make_app(db_session, other, status=ApplicationStatus.INTERVIEW, board_position=1)

    repo = ApplicationRepository(db_session)
    result = await repo.list_for_user(user.id, status=ApplicationStatus.INTERVIEW)
    assert [a.id for a in result] == [first.id, second.id, third.id]
    assert list(await repo.list_for_user(user.id, status=ApplicationStatus.REJECTED)) == []


async def test_list_for_user_ties_broken_by_created_at(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    later = await make_app(db_session, user, board_position=1000)
    earlier = await make_app(db_session, user, board_position=1000)
    await db_session.execute(
        text("UPDATE applications SET created_at = :ts WHERE id = :id"),
        [{"ts": T0 + timedelta(hours=1), "id": later.id}, {"ts": T0, "id": earlier.id}],
    )
    result = await ApplicationRepository(db_session).list_for_user(
        user.id, status=ApplicationStatus.APPLIED
    )
    assert [a.id for a in result] == [earlier.id, later.id]


async def test_list_for_user_pagination_and_clamping(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    apps = [await make_app(db_session, user, board_position=(i + 1) * 1000) for i in range(5)]
    repo = ApplicationRepository(db_session)
    status = ApplicationStatus.APPLIED
    page1 = await repo.list_for_user(user.id, status=status, limit=2, offset=0)
    page2 = await repo.list_for_user(user.id, status=status, limit=2, offset=2)
    page3 = await repo.list_for_user(user.id, status=status, limit=2, offset=4)
    assert [a.id for a in [*page1, *page2, *page3]] == [a.id for a in apps]
    assert list(await repo.list_for_user(user.id, offset=5)) == []
    assert len(await repo.list_for_user(user.id, limit=0)) == 1
    assert len(await repo.list_for_user(user.id, limit=10_000)) == 5
    clamped = await repo.list_for_user(user.id, status=status, limit=1, offset=-3)
    assert [a.id for a in clamped] == [apps[0].id]


async def test_list_for_user_empty(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    assert list(await ApplicationRepository(db_session).list_for_user(user.id)) == []
    assert list(await ApplicationRepository(db_session).list_for_user(uuid.uuid4())) == []


async def test_next_board_position(db_session: AsyncSession) -> None:
    user, other = await make_user(db_session), await make_user(db_session)
    repo = ApplicationRepository(db_session)
    assert await repo.next_board_position(user.id, ApplicationStatus.APPLIED) == BOARD_POSITION_GAP

    await make_app(db_session, user, status=ApplicationStatus.APPLIED, board_position=1000)
    await make_app(db_session, user, status=ApplicationStatus.APPLIED, board_position=4500)
    await make_app(db_session, user, status=ApplicationStatus.OFFER, board_position=99_000)
    await make_app(db_session, other, status=ApplicationStatus.APPLIED, board_position=50_000)

    assert await repo.next_board_position(user.id, ApplicationStatus.APPLIED) == 5500
    assert await repo.next_board_position(user.id, ApplicationStatus.OFFER) == 100_000
    assert await repo.next_board_position(user.id, ApplicationStatus.REJECTED) == 1000
    assert await repo.next_board_position(other.id, ApplicationStatus.APPLIED) == 51_000


async def test_next_board_position_with_zero_and_negative_max(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    repo = ApplicationRepository(db_session)
    await make_app(db_session, user, board_position=-5000)
    assert await repo.next_board_position(user.id, ApplicationStatus.APPLIED) == -4000
    await make_app(db_session, user, status=ApplicationStatus.OFFER, board_position=0)
    assert await repo.next_board_position(user.id, ApplicationStatus.OFFER) == 1000


async def test_find_by_job_hash_scoped_and_ordered(db_session: AsyncSession) -> None:
    user, other = await make_user(db_session), await make_user(db_session)
    description = "Senior Python engineer\n\n  FastAPI  "
    job_hash = text_hash(description)
    a1 = await make_app(db_session, user, job_description=description, job_hash=job_hash)
    a2 = await make_app(db_session, user, job_description=description, job_hash=job_hash)
    await db_session.execute(
        text("UPDATE applications SET created_at = :ts WHERE id = :id"),
        [{"ts": T0 + timedelta(hours=1), "id": a1.id}, {"ts": T0, "id": a2.id}],
    )
    await make_app(db_session, user, job_hash=text_hash("something else"))
    await make_app(db_session, other, job_hash=job_hash)

    repo = ApplicationRepository(db_session)
    found = await repo.find_by_job_hash(user.id, job_hash)
    assert [a.id for a in found] == [a2.id, a1.id]
    assert list(await repo.find_by_job_hash(user.id, "0" * 64)) == []


async def test_job_description_max_length_boundary(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    ok = await make_app(db_session, user, job_description="é" * 50_000)
    assert ok.job_description is not None
    with pytest.raises(RepositoryValidationError) as info:
        async with db_session.begin_nested():
            await make_app(db_session, user, job_description="x" * 50_001)
    assert info.value.constraint == "ck_applications_job_description_length"


async def test_notes_max_length_boundary(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    app = await make_app(db_session, user)
    repo = ApplicationRepository(db_session)
    await repo.update(app, notes="ñ" * 10_000)
    with pytest.raises(RepositoryValidationError) as info:
        async with db_session.begin_nested():
            await repo.update(app, notes="n" * 10_001)
    assert info.value.constraint == "ck_applications_notes_length"


@pytest.mark.parametrize(
    "bad_hash",
    ["A" * 64, "g" * 64, "0" * 63, text_hash("x").upper(), " " + "0" * 63],
)
async def test_job_hash_format_check(db_session: AsyncSession, bad_hash: str) -> None:
    user = await make_user(db_session)
    await make_app(db_session, user, job_hash=None)
    await make_app(db_session, user, job_hash=text_hash("ok"))
    with pytest.raises(RepositoryValidationError) as info:
        async with db_session.begin_nested():
            await make_app(db_session, user, job_hash=bad_hash)
    assert info.value.constraint == "ck_applications_job_hash_format"


async def test_not_null_violation_is_validation_error(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    with pytest.raises(RepositoryValidationError):
        async with db_session.begin_nested():
            await ApplicationRepository(db_session).add(
                Application(
                    user_id=user.id,
                    company=None,
                    role="Dev",
                    status=ApplicationStatus.APPLIED,
                    board_position=1000,
                )
            )


async def test_invalid_status_rejected_by_check_constraint(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    with pytest.raises(Exception, match="ck_applications_status"):
        async with db_session.begin_nested():
            await db_session.execute(
                text(
                    "INSERT INTO applications (id, user_id, company, role, status, board_position)"
                    " VALUES (:id, :user_id, 'Acme', 'Dev', 'GHOSTED', 1000)"
                ),
                {"id": uuid.uuid4(), "user_id": user.id},
            )


async def test_invalid_status_through_repository_update_is_validation_error(
    db_session: AsyncSession,
) -> None:
    user = await make_user(db_session)
    app = await make_app(db_session, user)
    with pytest.raises(RepositoryValidationError) as info:
        async with db_session.begin_nested():
            await ApplicationRepository(db_session).update(app, status="GHOSTED")
    assert info.value.constraint == "ck_applications_status"


async def test_application_requires_existing_user(db_session: AsyncSession) -> None:
    with pytest.raises(RepositoryValidationError) as info:
        async with db_session.begin_nested():
            await ApplicationRepository(db_session).add(
                Application(
                    user_id=uuid.uuid4(),
                    company="Acme",
                    role="Dev",
                    status=ApplicationStatus.APPLIED,
                    board_position=1000,
                )
            )
    assert info.value.constraint == "fk_applications_user_id_users"


# --- status history ----------------------------------------------------------------------


async def test_history_add_and_list_ordered(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    app = await make_app(db_session, user)
    other_app = await make_app(db_session, user)
    created = await add_history(db_session, app, changed_at=T0)
    offer = await add_history(
        db_session,
        app,
        ApplicationStatus.OFFER,
        from_status=ApplicationStatus.INTERVIEW,
        changed_at=T0 + timedelta(days=10),
    )
    interview = await add_history(
        db_session,
        app,
        ApplicationStatus.INTERVIEW,
        from_status=ApplicationStatus.APPLIED,
        changed_at=T0 + timedelta(days=3),
    )
    await add_history(db_session, other_app)

    rows = await ApplicationStatusHistoryRepository(db_session).list_for_application(
        user.id, app.id
    )
    assert [r.id for r in rows] == [created.id, interview.id, offer.id]
    assert rows[0].from_status is None
    assert rows[2].from_status is ApplicationStatus.INTERVIEW
    assert rows[1].changed_at == T0 + timedelta(days=3)


async def test_history_default_changed_at_uses_clock_timestamp(db_session: AsyncSession) -> None:
    """Default changed_at advances inside one transaction (clock_timestamp, not now())."""
    user = await make_user(db_session)
    app = await make_app(db_session, user)
    first = await add_history(db_session, app)
    second = await add_history(
        db_session, app, ApplicationStatus.INTERVIEW, from_status=ApplicationStatus.APPLIED
    )
    tx_now = await db_session.scalar(select(func.now()))
    assert first.changed_at.tzinfo is not None
    assert first.changed_at.utcoffset() == timedelta(0)
    assert tx_now is not None
    assert tx_now <= first.changed_at < second.changed_at
    assert first.created_at == second.created_at == tx_now

    rows = await ApplicationStatusHistoryRepository(db_session).list_for_application(
        user.id, app.id
    )
    assert [r.id for r in rows] == [first.id, second.id]


async def test_history_add_requires_ownership(db_session: AsyncSession) -> None:
    owner, intruder = await make_user(db_session), await make_user(db_session)
    app = await make_app(db_session, owner)
    repo = ApplicationStatusHistoryRepository(db_session)
    assert await repo.add(intruder.id, app.id, None, ApplicationStatus.APPLIED) is None
    assert await repo.add(owner.id, uuid.uuid4(), None, ApplicationStatus.APPLIED) is None
    assert await count(db_session, ApplicationStatusHistory, application_id=app.id) == 0


async def test_history_list_scoped_to_owner(db_session: AsyncSession) -> None:
    owner, intruder = await make_user(db_session), await make_user(db_session)
    app = await make_app(db_session, owner)
    repo = ApplicationStatusHistoryRepository(db_session)
    await add_history(db_session, app)
    assert len(await repo.list_for_application(owner.id, app.id)) == 1
    assert list(await repo.list_for_application(intruder.id, app.id)) == []
    assert list(await repo.list_for_application(owner.id, uuid.uuid4())) == []


async def test_status_history_relationship_order_has_tie_breakers(
    db_session: AsyncSession,
) -> None:
    user = await make_user(db_session)
    app = await make_app(db_session, user)
    late = await add_history(db_session, app, changed_at=T0 + timedelta(days=1))
    tie_b = await add_history(db_session, app, changed_at=T0)
    tie_a = await add_history(db_session, app, changed_at=T0)
    # Same changed_at and created_at: id is the final tie-breaker.
    tie_first, tie_second = sorted((tie_a, tie_b), key=lambda r: r.id)
    app_id = app.id
    db_session.expunge_all()

    stmt = (
        select(Application)
        .where(Application.id == app_id)
        .options(selectinload(Application.status_history))
    )
    loaded = (await db_session.scalars(stmt)).one()
    assert [r.id for r in loaded.status_history] == [tie_first.id, tie_second.id, late.id]


async def test_history_invalid_to_status_rejected(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    app = await make_app(db_session, user)
    with pytest.raises(Exception, match="ck_application_status_history_to_status"):
        async with db_session.begin_nested():
            await db_session.execute(
                text(
                    "INSERT INTO application_status_history (id, application_id, to_status)"
                    " VALUES (:id, :app_id, 'NOPE')"
                ),
                {"id": uuid.uuid4(), "app_id": app.id},
            )


# --- resumes -----------------------------------------------------------------------------


async def test_resume_get_and_list_scoped(db_session: AsyncSession) -> None:
    owner, other = await make_user(db_session), await make_user(db_session)
    older = await make_resume(db_session, owner, created_at=T0)
    newer = await make_resume(db_session, owner, created_at=T0 + timedelta(days=1))
    foreign = await make_resume(db_session, other)
    repo = ResumeRepository(db_session)

    assert await repo.get_for_user(owner.id, older.id) is older
    assert await repo.get_for_user(other.id, older.id) is None
    assert await repo.get_for_user(owner.id, foreign.id) is None

    listed = await repo.list_for_user(owner.id)
    assert [r.id for r in listed] == [newer.id, older.id]
    assert [r.id for r in await repo.list_for_user(owner.id, limit=1, offset=1)] == [older.id]
    assert len(await repo.list_for_user(owner.id, limit=0, offset=-1)) == 1
    assert list(await repo.list_for_user(owner.id, offset=2)) == []
    assert [r.id for r in await repo.list_for_user(other.id)] == [foreign.id]


async def test_get_by_content_hash_scoped(db_session: AsyncSession) -> None:
    owner, other = await make_user(db_session), await make_user(db_session)
    raw = "Python  developer\n\nFastAPI"
    resume = await make_resume(db_session, owner, raw)
    repo = ResumeRepository(db_session)
    assert await repo.get_by_content_hash(owner.id, text_hash("Python developer FastAPI")) is resume
    assert await repo.get_by_content_hash(other.id, text_hash(raw)) is None
    assert await repo.get_by_content_hash(owner.id, "0" * 64) is None


async def test_same_content_allowed_for_different_users(db_session: AsyncSession) -> None:
    a, b = await make_user(db_session), await make_user(db_session)
    await make_resume(db_session, a, "same text")
    await make_resume(db_session, b, "same text")
    assert await count(db_session, Resume, content_hash=text_hash("same text")) >= 2


async def test_duplicate_content_hash_conflict(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    await make_resume(db_session, user, "My resume")
    with pytest.raises(RepositoryConflictError) as info:
        async with db_session.begin_nested():
            await make_resume(db_session, user, "  My   resume ")
    assert isinstance(info.value, ConflictError)
    assert info.value.constraint == "uq_resumes_user_content_hash"


@pytest.mark.parametrize("bad_hash", ["F" * 64, "z" * 64, "0" * 63, ""])
async def test_content_hash_format_check(db_session: AsyncSession, bad_hash: str) -> None:
    user = await make_user(db_session)
    with pytest.raises(RepositoryValidationError) as info:
        async with db_session.begin_nested():
            await ResumeRepository(db_session).add(
                Resume(user_id=user.id, raw_text="text", content_hash=bad_hash)
            )
    assert info.value.constraint == "ck_resumes_content_hash_format"


async def test_raw_text_max_length_boundary(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    await make_resume(db_session, user, "日" * 50_000)
    with pytest.raises(RepositoryValidationError) as info:
        async with db_session.begin_nested():
            await make_resume(db_session, user, "y" * 50_001)
    assert info.value.constraint == "ck_resumes_raw_text_length"


async def test_resume_update_cannot_touch_is_active(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    resume = await make_resume(db_session, user)
    with pytest.raises(ValueError, match="is_active"):
        await ResumeRepository(db_session).update(resume, is_active=True)
    assert resume.is_active is False


async def test_get_active_none_when_no_active(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    resume = await make_resume(db_session, user)
    assert resume.is_active is False
    assert await ResumeRepository(db_session).get_active(user.id) is None


async def test_set_active_switches_active_resume(db_session: AsyncSession) -> None:
    user, other = await make_user(db_session), await make_user(db_session)
    r1 = await make_resume(db_session, user)
    r2 = await make_resume(db_session, user)
    foreign_active = await make_resume(db_session, other, is_active=True)
    repo = ResumeRepository(db_session)

    assert await repo.set_active(user.id, r1.id) is r1
    assert r1.is_active is True
    assert await repo.get_active(user.id) is r1

    assert await repo.set_active(user.id, r2.id) is r2
    assert r2.is_active is True
    assert r1.is_active is False
    assert await repo.get_active(user.id) is r2
    assert await count(db_session, Resume, user_id=user.id, is_active=True) == 1

    # Idempotent on the already active resume.
    assert await repo.set_active(user.id, r2.id) is r2
    assert await repo.get_active(user.id) is r2

    # Other users are untouched.
    assert await repo.get_active(other.id) is foreign_active


async def test_set_active_refreshes_updated_at_of_both_resumes(db_session: AsyncSession) -> None:
    """Regression: the deactivated resume's updated_at is refreshed and readable without
    lazy IO (a bulk UPDATE left it expired, and reading it raised MissingGreenlet)."""
    user = await make_user(db_session)
    previous = await make_resume(db_session, user, is_active=True)
    target = await make_resume(db_session, user)
    await db_session.execute(
        text("UPDATE resumes SET updated_at = :ts WHERE user_id = :uid"),
        {"ts": T0, "uid": user.id},
    )
    await db_session.refresh(previous)
    await db_session.refresh(target)
    assert previous.updated_at == target.updated_at == T0

    assert await ResumeRepository(db_session).set_active(user.id, target.id) is target

    # Plain attribute access, no refresh: values came back with RETURNING.
    assert previous.is_active is False
    assert previous.updated_at > T0
    assert target.updated_at > T0
    stored = await db_session.scalar(select(Resume.updated_at).where(Resume.id == previous.id))
    assert stored == previous.updated_at


async def test_set_active_not_owned_returns_none(db_session: AsyncSession) -> None:
    owner, intruder = await make_user(db_session), await make_user(db_session)
    resume = await make_resume(db_session, owner)
    intruder_active = await make_resume(db_session, intruder, is_active=True)
    repo = ResumeRepository(db_session)
    assert await repo.set_active(intruder.id, resume.id) is None
    assert await repo.set_active(owner.id, uuid.uuid4()) is None
    assert resume.is_active is False
    assert await repo.get_active(intruder.id) is intruder_active


async def test_second_active_resume_violates_partial_unique_index(
    db_session: AsyncSession,
) -> None:
    user = await make_user(db_session)
    await make_resume(db_session, user, is_active=True)
    with pytest.raises(RepositoryConflictError) as info:
        async with db_session.begin_nested():
            await make_resume(db_session, user, is_active=True)
    assert info.value.constraint == "uq_resumes_user_active"
    # Inactive ones are unrestricted.
    await make_resume(db_session, user)
    await make_resume(db_session, user)
    assert await count(db_session, Resume, user_id=user.id) == 3


async def test_resume_delete_for_user_scoped(db_session: AsyncSession) -> None:
    owner, intruder = await make_user(db_session), await make_user(db_session)
    resume = await make_resume(db_session, owner)
    resume_id = resume.id
    repo = ResumeRepository(db_session)
    assert await repo.delete_for_user(intruder.id, resume_id) is False
    assert await repo.delete_for_user(owner.id, uuid.uuid4()) is False
    assert await count(db_session, Resume, id=resume_id) == 1
    assert await repo.delete_for_user(owner.id, resume_id) is True
    assert await count(db_session, Resume, id=resume_id) == 0


# --- cascades ----------------------------------------------------------------------------


async def test_delete_user_cascades_to_applications_resumes_history(
    db_session: AsyncSession,
) -> None:
    user, survivor = await make_user(db_session), await make_user(db_session)
    app = await make_app(db_session, user)
    await add_history(db_session, app)
    await make_resume(db_session, user, is_active=True)
    kept_app = await make_app(db_session, survivor)
    await make_resume(db_session, survivor)
    user_id, app_id = user.id, app.id

    await UserRepository(db_session).delete(user)
    db_session.expunge_all()

    assert await count(db_session, User, id=user_id) == 0
    assert await count(db_session, Application, user_id=user_id) == 0
    assert await count(db_session, Resume, user_id=user_id) == 0
    assert await count(db_session, ApplicationStatusHistory, application_id=app_id) == 0
    assert await count(db_session, Application, id=kept_app.id) == 1
    assert await count(db_session, Resume, user_id=survivor.id) == 1


async def test_application_delete_for_user_cascades_to_history(db_session: AsyncSession) -> None:
    user, intruder = await make_user(db_session), await make_user(db_session)
    app = await make_app(db_session, user)
    sibling = await make_app(db_session, user)
    for target in (app, app, sibling):
        await add_history(db_session, target)
    app_id = app.id
    repo = ApplicationRepository(db_session)

    assert await repo.delete_for_user(intruder.id, app_id) is False
    assert await repo.delete_for_user(user.id, uuid.uuid4()) is False
    assert await count(db_session, Application, id=app_id) == 1

    assert await repo.delete_for_user(user.id, app_id) is True
    db_session.expunge_all()

    assert await count(db_session, Application, id=app_id) == 0
    assert await count(db_session, ApplicationStatusHistory, application_id=app_id) == 0
    assert await count(db_session, ApplicationStatusHistory, application_id=sibling.id) == 1
    assert await count(db_session, User, id=user.id) == 1
