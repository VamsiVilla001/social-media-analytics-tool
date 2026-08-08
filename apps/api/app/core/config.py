"""Application settings — every secret comes from the environment."""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

API_DIR = Path(__file__).resolve().parents[2]          # apps/api
REPO_ROOT = API_DIR.parents[1]                          # repository root


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", API_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application -----------------------------------------------------
    app_name: str = "Tesseract Social Intelligence"
    environment: Literal["development", "staging", "production"] = "development"
    api_prefix: str = "/api"
    log_level: str = "INFO"
    log_json: bool = False

    # --- Database --------------------------------------------------------
    database_url: str = (
        "postgresql+asyncpg://tesseract:tesseract@localhost:5432/tesseract_si"
    )
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo: bool = False

    # --- Security --------------------------------------------------------
    secret_key: str = "insecure-development-key-change-me"
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 14
    refresh_cookie_name: str = "tsi_refresh"
    refresh_cookie_secure: bool = False
    refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    credential_encryption_key: str = ""
    # NoDecode is required: without it pydantic-settings tries to JSON-decode any
    # complex-typed field coming from a dotenv file *before* validators run, so the
    # documented `CORS_ORIGINS=http://localhost:3000` would raise a parse error.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    rate_limit_enabled: bool = True
    rate_limit_auth_per_minute: int = 10
    rate_limit_write_per_minute: int = 120
    rate_limit_read_per_minute: int = 600

    # --- Seed ------------------------------------------------------------
    seed_admin_email: str = "admin@tesseract.gg"
    seed_admin_password: str = ""
    seed_admin_name: str = "Tesseract Admin"

    # --- Collector -------------------------------------------------------
    collector_enabled: bool = True
    collector_tick_seconds: float = 2.0
    collector_lease_seconds: int = 60
    collector_max_concurrent_sources: int = 32
    collector_batch_size: int = 200
    collector_max_backoff_seconds: int = 300

    # --- Processing / analytics -----------------------------------------
    processing_enabled: bool = True
    processing_batch_size: int = 500
    processing_interval_seconds: float = 2.0
    snapshot_interval_seconds: float = 30.0
    spike_window_seconds: int = 60
    spike_baseline_windows: int = 10
    spike_min_multiplier: float = 2.5
    spike_min_messages: int = 30

    embedding_provider: Literal["local", "sentence_transformers"] = "local"
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_dim: int = 384
    topic_min_messages: int = 40
    topic_max_clusters: int = 8

    # --- AI --------------------------------------------------------------
    anthropic_api_key: str = ""
    ai_model: str = "claude-opus-5"
    ai_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    ai_max_tokens: int = 16000
    ai_sample_messages: int = 300

    # --- Platform HTTP ---------------------------------------------------
    youtube_api_key: str = ""
    instagram_access_token: str = ""
    instagram_graph_version: str = "v21.0"
    http_timeout_seconds: float = 20.0
    http_max_retries: int = 4

    # --- Platform sign-in (OAuth) ----------------------------------------
    # Register the apps once with Google and Meta, then operators connect their
    # own accounts from the Connections screen — no key is ever pasted by hand.
    public_api_url: str = "http://localhost:8000"
    web_base_url: str = "http://localhost:3000"

    google_client_id: str = ""
    google_client_secret: str = ""
    # youtube.force-ssl is required to read live chat; readonly covers video comments.
    google_scopes: str = (
        "https://www.googleapis.com/auth/youtube.readonly "
        "https://www.googleapis.com/auth/youtube.force-ssl"
    )

    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_scopes: str = (
        "instagram_basic,instagram_manage_comments,"
        "pages_show_list,pages_read_engagement,business_management"
    )

    oauth_state_ttl_seconds: int = 900
    # Refresh an access token this long before it actually expires.
    oauth_refresh_leeway_seconds: int = 300

    @property
    def google_oauth_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def meta_oauth_configured(self) -> bool:
        return bool(self.meta_app_id and self.meta_app_secret)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def sync_database_url(self) -> str:
        """Synchronous URL for Alembic."""
        return self.database_url.replace("+asyncpg", "+psycopg")

    @property
    def ai_enabled(self) -> bool:
        return bool(self.anthropic_api_key)


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
