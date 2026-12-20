from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve repository root .env (backend/app/core/config.py -> repo root is 3 levels up)
ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env files."""

    model_config = SettingsConfigDict(
        env_file=(ROOT_ENV_FILE, ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "TrustLayer AI"
    app_version: str = "0.1.0"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # Database (no hardcoded credentials — set DATABASE_URL in environment or .env)
    database_url: str = Field(default="", repr=False)

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"

    # LLM provider configuration (placeholders for later phases)
    llm_api_key: SecretStr = Field(default_factory=lambda: SecretStr(""))
    llm_model: str = ""


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()

