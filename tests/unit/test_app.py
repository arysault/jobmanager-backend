import importlib.util
import json
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

import app.main as main_module
from app import __version__
from app.core.exceptions import ConflictError, DomainError, register_exception_handlers
from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------------------------- lifespan


def test_lifespan_builds_and_disposes_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    dispose = AsyncMock()
    fake_engine = MagicMock(dispose=dispose)
    monkeypatch.setattr(main_module, "build_engine", lambda: fake_engine)
    app = create_app()
    with TestClient(app):
        assert app.state.engine is fake_engine
        assert app.state.session_factory is not None
        dispose.assert_not_awaited()
    dispose.assert_awaited_once()


def test_create_app_does_not_build_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> None:
        raise AssertionError("engine must not be built at app creation")

    monkeypatch.setattr(main_module, "build_engine", boom)
    app = create_app()
    assert app.title == "Jobs Manager API"
    assert app.version == __version__


# ------------------------------------------------------------------------------------ CORS


@pytest.fixture
def cors_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com"]')
    monkeypatch.setattr(main_module, "build_engine", lambda: MagicMock(dispose=AsyncMock()))
    with TestClient(create_app()) as c:
        yield c


def _preflight(c: TestClient, origin: str) -> Any:
    return c.options(
        "/health/ready",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )


def test_cors_preflight_allows_configured_origin(cors_client: TestClient) -> None:
    r = _preflight(cors_client, "https://app.example.com")
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "https://app.example.com"
    assert "access-control-allow-credentials" not in r.headers
    assert "POST" in r.headers["access-control-allow-methods"]
    assert "TRACE" not in r.headers["access-control-allow-methods"]
    assert "content-type" in r.headers["access-control-allow-headers"].lower()


def test_cors_preflight_on_liveness_probe(cors_client: TestClient) -> None:
    r = cors_client.options(
        "/health/live",
        headers={"Origin": "https://app.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "https://app.example.com"
    assert "GET" in r.headers["access-control-allow-methods"]


def test_cors_preflight_rejects_other_origin(cors_client: TestClient) -> None:
    r = _preflight(cors_client, "https://evil.example.com")
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers


async def test_cors_other_origin_not_reflected(client: AsyncClient) -> None:
    r = await client.get("/health/ready", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in r.headers


# --------------------------------------------------------------------------- routing errors


async def test_unknown_route_returns_error_shape_404(client: AsyncClient) -> None:
    r = await client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.json() == {"error": {"code": "not_found", "message": "Not Found"}}


async def test_wrong_method_returns_405(client: AsyncClient) -> None:
    r = await client.post("/health/ready")
    assert r.status_code == 405
    assert r.json() == {"error": {"code": "method_not_allowed", "message": "Method Not Allowed"}}
    assert "GET" in r.headers["allow"]


async def test_validation_error_shape_without_input_values(app: FastAPI) -> None:
    class Body(BaseModel):
        n: int

    @app.post("/_v")
    async def v(body: Body) -> None: ...

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/_v", json={"n": "secret-value"})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert err["details"][0]["loc"] == ["body", "n"]
    assert set(err["details"][0]) == {"loc", "msg", "type"}
    assert "secret-value" not in r.text


async def test_unhandled_exception_returns_generic_500(
    app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    @app.get("/_boom")
    async def boom() -> None:
        raise RuntimeError("db password hunter2")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://t") as c:
        r = await c.get("/_boom")
    assert r.status_code == 500
    assert r.json() == {"error": {"code": "internal_error", "message": "internal server error"}}
    assert "hunter2" not in r.text
    errors = [rec for rec in caplog.records if rec.levelname == "ERROR"]
    assert errors
    assert all(rec.exc_info is None for rec in errors)
    assert "RuntimeError" in caplog.text
    assert "GET /_boom" in caplog.text
    assert "hunter2" not in caplog.text


async def test_http_exception_codes(app: FastAPI) -> None:
    @app.get("/_teapot")
    async def teapot() -> None:
        raise HTTPException(status_code=418, detail="short and stout")

    @app.get("/_bad")
    async def bad() -> None:
        raise HTTPException(status_code=502, detail="upstream")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r1 = await c.get("/_teapot")
        r2 = await c.get("/_bad")
    assert r1.json()["error"] == {"code": "im_a_teapot", "message": "short and stout"}
    assert r2.json()["error"] == {"code": "http_error", "message": "upstream"}


# ------------------------------------------------------------------- DomainError subclasses


async def test_custom_domain_error_subclass_is_mapped() -> None:
    class QuotaExceededError(DomainError):
        status_code = 429
        code = "quota_exceeded"

    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/q")
    async def q() -> None:
        raise QuotaExceededError()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/q")
    assert r.status_code == 429
    assert r.json() == {"error": {"code": "quota_exceeded", "message": "quota exceeded"}}


async def test_domain_error_handler_registered_on_real_app(app: FastAPI) -> None:
    @app.get("/_conflict")
    async def conflict() -> None:
        raise ConflictError("dup")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/_conflict")
    assert r.status_code == 409
    assert r.json() == {"error": {"code": "conflict", "message": "dup"}}


async def test_domain_error_unicode_message() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/u")
    async def u() -> None:
        raise ConflictError("empresa já existe — 日本語")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/u")
    assert r.json()["error"]["message"] == "empresa já existe — 日本語"


# ----------------------------------------------------------------------------------- OpenAPI


def test_openapi_documents_health_200_and_503(app: FastAPI) -> None:
    spec = app.openapi()
    assert "/api/v1/health" not in spec["paths"]
    op = spec["paths"]["/health/ready"]["get"]
    assert "422" not in op["responses"]
    assert set(op["responses"]) >= {"200", "500", "503"}
    ref503 = op["responses"]["503"]["content"]["application/json"]["schema"]["$ref"]
    assert ref503.endswith("/ErrorResponse")
    assert "ErrorResponse" in spec["components"]["schemas"]


def test_openapi_documents_liveness(app: FastAPI) -> None:
    spec = app.openapi()
    op = spec["paths"]["/health/live"]["get"]
    assert op["operationId"] == "get_liveness_health_live_get"
    assert "parameters" not in op
    assert set(op["responses"]) == {"200", "500"}
    ref200 = op["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert ref200.endswith("/LivenessRead")
    assert spec["paths"]["/health/ready"]["get"]["operationId"] == (
        "get_readiness_health_ready_get"
    )


def test_openapi_title_and_version_are_constant(app: FastAPI) -> None:
    info = app.openapi()["info"]
    assert info["title"] == "Jobs Manager API"
    assert info["version"] == __version__


def test_version_matches_pyproject() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["version"] == __version__


def test_committed_openapi_matches_app(app: FastAPI) -> None:
    committed = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
    assert committed == app.openapi()


# ---------------------------------------------------------------------------------- migration


def _load_migration() -> Any:
    path = ROOT / "alembic" / "versions" / "0001_enable_pgvector.py"
    spec = importlib.util.spec_from_file_location("migration_0001", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_metadata() -> None:
    m = _load_migration()
    assert m.revision == "0001"
    assert m.down_revision is None


def test_migration_upgrade_and_downgrade_sql(monkeypatch: pytest.MonkeyPatch) -> None:
    m = _load_migration()
    fake_op = MagicMock()
    monkeypatch.setattr(m, "op", fake_op)
    m.upgrade()
    fake_op.execute.assert_called_once_with("CREATE EXTENSION IF NOT EXISTS vector")
    fake_op.reset_mock()
    m.downgrade()
    fake_op.execute.assert_called_once_with("DROP EXTENSION IF EXISTS vector")


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_alembic_offline_upgrade_emits_extension_sql() -> None:
    r = _alembic("upgrade", "head", "--sql")
    assert r.returncode == 0, r.stderr
    assert "CREATE EXTENSION IF NOT EXISTS vector;" in r.stdout
    assert "INSERT INTO alembic_version" in r.stdout


def test_alembic_offline_downgrade_emits_drop_sql() -> None:
    r = _alembic("downgrade", "0001:base", "--sql")
    assert r.returncode == 0, r.stderr
    assert "DROP EXTENSION IF EXISTS vector;" in r.stdout
    assert "DELETE FROM alembic_version" in r.stdout


def test_alembic_has_single_head() -> None:
    r = _alembic("heads")
    assert r.returncode == 0, r.stderr
    assert (r.stdout + r.stderr).count("(head)") == 1
