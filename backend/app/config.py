"""Application settings, read from environment variables (and backend/.env locally)."""
from functools import lru_cache

from pydantic import field_validator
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
    app_encryption_key: str | None = None  # Fernet key: encrypts evaluator TMS keys at rest

    # Eval API: TMS calls made inside a request use a shorter timeout so replies stay fast.
    eval_tms_timeout_seconds: float = 10.0

    # Timing / conversation settings
    reminder_delay_minutes: int = 60
    handoff_delay_minutes: int = 60
    app_timezone: str = "Asia/Kolkata"

    # Background worker (sync every 5 min, due jobs every 30 s). Off by default; turn on in deployment.
    worker_enabled: bool = False
    sync_interval_seconds: int = 300
    jobs_interval_seconds: int = 30
    initiate_batch_size: int = 200

    # WhatsApp-style customer chat (/chat): creates demo deliveries in our own sandbox tenant.
    customer_chat_enabled: bool = True

    # Operations console (S9). A demo operator is created at startup so judges can log in (README: test logins).
    # The session-signing secret defaults to one derived from APP_ENCRYPTION_KEY, so no extra env var is needed.
    console_demo_enabled: bool = True
    console_demo_name: str = "Demo NDR Desk"
    console_demo_email: str = "ops@ndr-rescue.demo"
    console_demo_password: str = "rescue-demo-2026"
    console_session_hours: int = 12
    console_session_secret: str | None = None

    @field_validator("database_url")
    @classmethod
    def _use_psycopg_driver(cls, value: str | None) -> str | None:
        """Hosting providers give 'postgres://...' URLs; SQLAlchemy needs 'postgresql+psycopg://...'."""
        if value and value.startswith("postgres://"):
            return "postgresql+psycopg://" + value[len("postgres://"):]
        if value and value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value[len("postgresql://"):]
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()