from functools import lru_cache
from typing import Any, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "jobmanager-api"
    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    database_url: str = "postgresql+asyncpg://jobmanager:jobmanager@localhost:5432/jobmanager"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://localhost:3000"]
    )

    llm_provider: Literal["fake", "claude_subscription", "ollama", "anthropic"] = "fake"
    anthropic_api_key: SecretStr | None = None
    llm_model: str = "claude-sonnet-5-5"
    llm_timeout_seconds: float = Field(default=30, gt=0, le=120)
    llm_max_tokens: int = Field(default=2048, gt=0, le=16384)
    llm_max_retries: int = Field(default=1, ge=0, le=5)
    llm_monthly_budget_usd: float = Field(default=5.0, ge=0)
    ollama_base_url: str = "http://localhost:11434"

    @field_validator("anthropic_api_key", mode="before")
    @classmethod
    def _blank_key_is_none(cls, value: Any) -> Any:
        if value is None:
            return None
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        if isinstance(raw, str) and not raw.strip():
            return None
        return value

    @model_validator(mode="after")
    def _check_llm_and_deployment(self) -> Self:
        try:
            db_host = make_url(self.database_url).host
        except ArgumentError:
            # Never echo the value: it may embed credentials.
            raise ValueError("invalid database_url") from None
        if self.llm_provider == "claude_subscription" and self.environment != "local":
            raise ValueError("llm_provider 'claude_subscription' is only allowed when local")
        if self.llm_provider == "anthropic" and self.anthropic_api_key is None:
            raise ValueError("anthropic_api_key is required when llm_provider is 'anthropic'")
        if self.environment == "production":
            if self.llm_provider not in ("anthropic", "fake"):
                raise ValueError("production only allows llm_provider 'anthropic' or 'fake'")
            if db_host in LOCAL_HOSTS:
                raise ValueError("database_url must not point to localhost in production")
            if "*" in self.cors_origins:
                raise ValueError("cors_origins must not contain '*' in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
