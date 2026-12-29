"""Safety guard that keeps integration tests away from non-disposable databases."""

import pytest

from tests.integration.conftest import unsafe_target_reason

LOCAL = "postgresql+asyncpg://u:secretpw@localhost:5432/jobmanager"
REMOTE = "postgresql+asyncpg://u:secretpw@prod.example.com:5432/jobmanager"
REMOTE_TEST = "postgresql+asyncpg://u:secretpw@ci.example.com:5432/jobmanager_test"


@pytest.mark.parametrize(
    "url",
    [
        LOCAL,
        "postgresql+asyncpg://u:p@127.0.0.1/jobmanager",
        "postgresql+asyncpg://u:p@[::1]/jobmanager",
        "postgresql+asyncpg://u:p@db:5432/jobmanager",
        REMOTE_TEST,
    ],
)
@pytest.mark.parametrize("environment", ["local", "test"])
def test_safe_targets(environment: str, url: str) -> None:
    assert unsafe_target_reason(environment, url, allow_any=False) is None


def test_remote_database_is_refused() -> None:
    reason = unsafe_target_reason("local", REMOTE, allow_any=False)
    assert reason is not None
    assert "ALLOW_INTEGRATION_DB" in reason
    assert "secretpw" not in reason
    assert "prod.example.com" not in reason


def test_remote_database_allowed_with_override() -> None:
    assert unsafe_target_reason("test", REMOTE, allow_any=True) is None


@pytest.mark.parametrize("url", [LOCAL, REMOTE_TEST, REMOTE])
@pytest.mark.parametrize("allow_any", [False, True])
def test_production_environment_always_refused(url: str, allow_any: bool) -> None:
    reason = unsafe_target_reason("production", url, allow_any=allow_any)
    assert reason is not None
    assert "production" in reason
