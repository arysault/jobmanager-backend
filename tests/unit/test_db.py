from datetime import datetime

import pytest
from fastapi import FastAPI, Request
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, MetaData, String, Table
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.schema import CreateIndex, CreateTable

from app.db import session as session_module
from app.db.base import NAMING_CONVENTION, Base
from app.db.session import build_engine, get_session


def test_base_uses_naming_convention() -> None:
    assert Base.metadata.naming_convention == NAMING_CONVENTION
    assert set(NAMING_CONVENTION) == {"ix", "uq", "ck", "fk", "pk"}


def test_naming_convention_generates_deterministic_names() -> None:
    md = MetaData(naming_convention=NAMING_CONVENTION)
    Table("parent", md, Column("id", Integer, primary_key=True))
    child = Table(
        "child",
        md,
        Column("id", Integer, primary_key=True),
        Column("parent_id", ForeignKey("parent.id")),
        Column("name", String, unique=True),
    )
    idx = Index(None, child.c.name)
    ddl = str(CreateTable(child).compile()) + str(CreateIndex(idx).compile())
    assert "pk_child" in ddl
    assert "fk_child_parent_id_parent" in ddl
    assert "uq_child_name" in ddl
    assert "ix_child_name" in ddl


def test_base_maps_datetime_to_timezone_aware() -> None:
    mapped = Base.type_annotation_map[datetime]
    assert isinstance(mapped, DateTime)
    assert mapped.timezone is True


def test_build_engine_uses_given_url_without_connecting() -> None:
    eng = build_engine("postgresql+asyncpg://u:p@localhost:1/db")
    assert eng.url.database == "db"
    assert eng.url.host == "localhost"


def test_build_engine_hides_parameters() -> None:
    eng = build_engine("postgresql+asyncpg://u:p@localhost:1/db")
    assert eng.sync_engine.hide_parameters is True


def test_build_engine_defaults_to_settings() -> None:
    assert build_engine().url.drivername == "postgresql+asyncpg"


def test_build_engine_sets_connect_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_create(url: str, **kwargs: object) -> None:
        captured.update(kwargs)

    monkeypatch.setattr(session_module, "create_async_engine", fake_create)
    build_engine("postgresql+asyncpg://u:p@localhost:1/db")
    assert captured["connect_args"] == {"timeout": 5}
    assert captured["pool_pre_ping"] is True


def test_importing_session_module_creates_no_engine() -> None:
    assert not hasattr(session_module, "engine")


def _request_with_factory(closed: list[bool]) -> Request:
    class _Session(AsyncSession):
        async def close(self) -> None:
            closed.append(True)

    eng = build_engine("postgresql+asyncpg://u:p@localhost:1/db")
    app = FastAPI()
    app.state.session_factory = lambda: _Session(bind=eng)
    return Request({"type": "http", "app": app, "headers": []})


async def test_get_session_yields_session_and_closes() -> None:
    closed: list[bool] = []
    gen = get_session(_request_with_factory(closed))
    session = await anext(gen)
    assert isinstance(session, AsyncSession)
    assert closed == []
    with pytest.raises(StopAsyncIteration):
        await anext(gen)
    assert closed == [True]


async def test_get_session_closes_on_error() -> None:
    closed: list[bool] = []
    gen = get_session(_request_with_factory(closed))
    await anext(gen)
    with pytest.raises(RuntimeError):
        await gen.athrow(RuntimeError("boom"))
    assert closed == [True]
