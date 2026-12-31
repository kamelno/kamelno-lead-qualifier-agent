"""
Application configuration via Pydantic Settings.
All values come from environment variables or .env file.
No secrets are hardcoded — ever.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App ──────────────────────────────────────────────────────────────────
    app_env: str = Field(default="development", description="development | production")
    debug: bool = Field(default=False)
    app_version: str = Field(default="1.0.0")

    # ── Security ─────────────────────────────────────────────────────────────
    api_key: SecretStr = Field(
        description="X-API-Key header value required on all protected endpoints"
    )

    # ── Database ─────────────────────────────────────────────────────────────
    database_url: PostgresDsn = Field(
        description="asyncpg DSN — postgresql+asyncpg://user:pass@host:port/db"
    )
    db_pool_size: int = Field(default=10)
    db_max_overflow: int = Field(default=20)
    db_pool_timeout: int = Field(default=30)
    db_pool_recycle: int = Field(default=1800)

    # ── LLM provider selection ───────────────────────────────────────────────
    llm_provider: Literal["anthropic", "gemini"] = Field(
        default="anthropic",
        description="Which LLM provider to use: 'anthropic' or 'gemini'",
    )

    # ── Anthropic (Claude) ────────────────────────────────────────────────────
    anthropic_api_key: SecretStr | None = Field(
        default=None,
        description="Anthropic API key — required when llm_provider=anthropic. "
                    "Get from console.anthropic.com",
    )
    llm_model: str = Field(default="claude-sonnet-4-6")
    llm_max_tokens: int = Field(default=1000)
    llm_temperature: float = Field(
        default=0.1,
        description="Low temperature = more consistent JSON output",
    )

    # ── Google Gemini ─────────────────────────────────────────────────────────
    gemini_api_key: SecretStr | None = Field(
        default=None,
        description="Google Gemini API key — required when llm_provider=gemini. "
                    "Get from aistudio.google.com",
    )
    gemini_model: str = Field(
        default="gemini-2.0-flash",
        description="Gemini model name used when llm_provider=gemini",
    )

    # ── Scoring thresholds ───────────────────────────────────────────────────
    hot_score_threshold: int = Field(default=70, ge=0, le=100)
    warm_score_threshold: int = Field(default=40, ge=0, le=100)
    conversation_history_limit: int = Field(
        default=5,
        description="Number of prior messages included in LLM context window",
    )

    # ── Rate limiting ─────────────────────────────────────────────────────────
    rate_limit_per_minute: int = Field(default=60)
    ingest_rate_limit_per_minute: int = Field(default=10)

    # ── Slack ─────────────────────────────────────────────────────────────────
    slack_bot_token: SecretStr | None = Field(default=None)
    slack_hot_leads_channel: str = Field(default="#hot-leads")
    slack_errors_channel: str = Field(default="#errors")

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def database_url_str(self) -> str:
        """Return DSN as plain string for SQLAlchemy."""
        return str(self.database_url)


@lru_cache
def get_settings() -> Settings:
    """
    Cached settings singleton.
    Use as a FastAPI dependency: settings: Settings = Depends(get_settings)
    Or import directly: from app.core.config import get_settings

    Call get_settings.cache_clear() in tests to reset after env changes.
    """
    return Settings()  # type: ignore[call-arg]
