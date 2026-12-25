"""Application settings, read from environment variables (and backend/.env locally)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "NDR Rescue AI"
    app_version: str = "0.1.0"
    app_env: str = "local"
    cors_origins: str = "http://localhost:3000"
    eval_api_enabled: bool = False

    # Secrets: never logged, never returned by any endpoint.
    database_url: str | None = None
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_tenant_id: str | None = None
    tms_api_key: str | None = None
    phone_hash_salt: str | None = None

    # Timing / conversation settings
    reminder_delay_minutes: int = 60
    handoff_delay_minutes: int = 60
    app_timezone: str = "Asia/Kolkata"

    # Background worker (sync every 5 min, due jobs every 30 s). Off by default; turn on in deployment.
    worker_enabled: bool = False
    sync_interval_seconds: int = 300
    jobs_interval_seconds: int = 30
    initiate_batch_size: int = 200

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()