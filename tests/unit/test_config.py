import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings


def make(**kwargs: object) -> Settings:
    return Settings(_env_file=None, **kwargs)  # type: ignore[arg-type]


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ENVIRONMENT", "LLM_PROVIDER", "DATABASE_URL", "CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    s = make()
    assert s.app_name == "jobmanager-api"
    assert s.environment == "local"
    assert s.llm_provider == "fake"
    assert s.anthropic_api_key is None
    assert s.llm_model == "claude-sonnet-5-5"
    assert s.llm_timeout_seconds == 30
    assert s.llm_max_tokens == 2048
    assert s.llm_max_retries == 1
    assert s.log_level == "INFO"
    assert s.llm_monthly_budget_usd == 5.0
    assert s.cors_origins == ["http://localhost:5173", "http://localhost:3000"]
    assert s.ollama_base_url == "http://localhost:11434"
    assert s.database_url.startswith("postgresql+asyncpg://")


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com"]')
    monkeypatch.setenv("LLM_MAX_TOKENS", "512")
    s = make()
    assert s.llm_provider == "ollama"
    assert s.cors_origins == ["https://app.example.com"]
    assert s.llm_max_tokens == 512


PROD = {"environment": "production", "database_url": "postgresql+asyncpg://u:p@db.internal/x"}


def test_non_local_rejects_claude_subscription() -> None:
    for env in ("production", "test"):
        with pytest.raises(ValidationError, match="claude_subscription"):
            make(environment=env, llm_provider="claude_subscription")


def test_production_anthropic_requires_key() -> None:
    with pytest.raises(ValidationError, match="anthropic_api_key"):
        make(**PROD, llm_provider="anthropic")


def test_production_anthropic_empty_key_rejected() -> None:
    with pytest.raises(ValidationError, match="anthropic_api_key"):
        make(**PROD, llm_provider="anthropic", anthropic_api_key="")


def test_production_anthropic_with_key_ok() -> None:
    s = make(**PROD, llm_provider="anthropic", anthropic_api_key="sk-test")
    assert s.anthropic_api_key is not None
    assert s.anthropic_api_key.get_secret_value() == "sk-test"
    assert "sk-test" not in repr(s)


def test_production_rejects_ollama() -> None:
    with pytest.raises(ValidationError, match="production only allows"):
        make(**PROD, llm_provider="ollama")


def test_production_fake_ok() -> None:
    assert make(**PROD).llm_provider == "fake"


def test_production_rejects_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="cors_origins"):
        make(**PROD, cors_origins=["*"])


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_production_rejects_local_database(host: str) -> None:
    with pytest.raises(ValidationError, match="database_url"):
        make(environment="production", database_url=f"postgresql+asyncpg://u:p@{host}/x")


def test_production_rejects_default_database() -> None:
    with pytest.raises(ValidationError, match="database_url"):
        make(environment="production")


@pytest.mark.parametrize("raw", ["", "   "])
def test_blank_api_key_becomes_none(raw: str) -> None:
    assert make(anthropic_api_key=raw).anthropic_api_key is None


def test_blank_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert make().anthropic_api_key is None


def test_local_allows_claude_subscription() -> None:
    s = make(environment="local", llm_provider="claude_subscription")
    assert s.llm_provider == "claude_subscription"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("llm_timeout_seconds", 0),
        ("llm_timeout_seconds", 121),
        ("llm_max_tokens", 0),
        ("llm_max_tokens", 16385),
        ("llm_max_retries", -1),
        ("llm_max_retries", 6),
        ("log_level", "TRACE"),
    ],
)
def test_bounds(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        make(**{field: value})


def test_negative_budget_rejected() -> None:
    with pytest.raises(ValidationError):
        make(llm_monthly_budget_usd=-1)


def test_get_settings_cached() -> None:
    assert get_settings() is get_settings()


def test_validation_error_does_not_leak_secrets() -> None:
    secret = "sk-ant-SUPERSECRET-1234"
    with pytest.raises(ValidationError) as exc:
        make(llm_provider="claude_subscription", environment="production", anthropic_api_key=secret)
    assert "SUPERSECRET" not in str(exc.value)
    assert "1234" not in str(exc.value)


def test_malformed_database_url_does_not_echo_value() -> None:
    with pytest.raises(ValidationError) as exc:
        make(database_url="not a url://user:hunter2@")
    assert "invalid database_url" in str(exc.value)
    assert "hunter2" not in str(exc.value)
