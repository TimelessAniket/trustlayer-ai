from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve repository root .env (backend/app/core/config.py -> repo root is 3 levels up)
ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

MIN_AUTH_SECRET_BYTES = 32


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env files."""

    model_config = SettingsConfigDict(
        env_file=(ROOT_ENV_FILE, ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    # Application
    app_name: str = "TrustLayer AI"
    app_version: str = "0.1.0"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    max_request_body_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)

    # Database (no hardcoded credentials — set DATABASE_URL in environment or .env)
    database_url: str = Field(default="", repr=False)

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"

    # Authentication & security (no hardcoded secrets — configure via environment or .env)
    auth_jwt_secret_key: SecretStr = Field(default_factory=lambda: SecretStr(""), repr=False)
    auth_jwt_issuer: str = "trustlayer-ai"
    auth_jwt_audience: str = "trustlayer-ai-api"
    auth_access_token_ttl_minutes: int = Field(default=15, ge=1, le=1440)
    auth_refresh_token_ttl_days: int = Field(default=14, ge=1, le=365)
    auth_api_key_pepper: SecretStr = Field(default_factory=lambda: SecretStr(""), repr=False)
    auth_api_key_pepper_version: int = Field(default=1, ge=1)
    auth_registration_enabled: bool | None = None
    auth_login_rate_limit_max_attempts: int = Field(default=5, ge=1, le=100)
    auth_login_rate_limit_window_seconds: int = Field(default=900, ge=1, le=86400)
    auth_cookie_secure: bool | None = None
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_refresh_cookie_name: str = "trustlayer_refresh_token"
    auth_csrf_cookie_name: str = "trustlayer_csrf_token"

    # LLM provider & optional judge configuration (external judging disabled by default)
    llm_judge_enabled: bool = False
    llm_provider: str = ""
    llm_base_url: str = ""
    llm_timeout_seconds: float = 15.0
    llm_allow_localhost_http: bool = False
    llm_api_key: SecretStr = Field(default_factory=lambda: SecretStr(""), repr=False)
    llm_model: str = ""

    @model_validator(mode="after")
    def _validate_auth_settings(self) -> "Settings":
        is_production = self.app_env.strip().lower() == "production"

        jwt_secret = self.auth_jwt_secret_key.get_secret_value()
        if is_production and not jwt_secret:
            raise ValueError(
                f"AUTH_JWT_SECRET_KEY must be configured (at least {MIN_AUTH_SECRET_BYTES} bytes) "
                "in production."
            )
        if jwt_secret and len(jwt_secret.encode("utf-8")) < MIN_AUTH_SECRET_BYTES:
            raise ValueError(
                f"AUTH_JWT_SECRET_KEY must be at least {MIN_AUTH_SECRET_BYTES} bytes."
            )

        api_pepper = self.auth_api_key_pepper.get_secret_value()
        if is_production and not api_pepper:
            raise ValueError(
                f"AUTH_API_KEY_PEPPER must be configured (at least {MIN_AUTH_SECRET_BYTES} bytes) "
                "in production."
            )
        if api_pepper and len(api_pepper.encode("utf-8")) < MIN_AUTH_SECRET_BYTES:
            raise ValueError(
                f"AUTH_API_KEY_PEPPER must be at least {MIN_AUTH_SECRET_BYTES} bytes."
            )

        issuer = self.auth_jwt_issuer.strip()
        if not issuer:
            raise ValueError("AUTH_JWT_ISSUER must not be empty.")
        self.auth_jwt_issuer = issuer

        audience = self.auth_jwt_audience.strip()
        if not audience:
            raise ValueError("AUTH_JWT_AUDIENCE must not be empty.")
        self.auth_jwt_audience = audience

        refresh_minutes = self.auth_refresh_token_ttl_days * 24 * 60
        if refresh_minutes <= self.auth_access_token_ttl_minutes:
            raise ValueError(
                "AUTH_REFRESH_TOKEN_TTL_DAYS must exceed AUTH_ACCESS_TOKEN_TTL_MINUTES."
            )

        if self.auth_registration_enabled is None:
            self.auth_registration_enabled = not is_production

        if self.auth_cookie_secure is None:
            self.auth_cookie_secure = is_production

        return self


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()

