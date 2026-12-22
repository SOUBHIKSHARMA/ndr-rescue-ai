"""Database engine, session factory and the base class for all table models."""
from collections.abc import Iterator

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

# Predictable names for indexes and constraints, so migrations stay stable.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Every table model inherits from this."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


_settings = get_settings()

# pool_pre_ping checks a pooled connection is still alive before using it.
engine: Engine | None = (
    create_engine(_settings.database_url, pool_pre_ping=True) if _settings.database_url else None
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def database_status() -> str:
    """Returns 'ok', 'unavailable' or 'not_configured'. Never exposes the URL or the error text."""
    if engine is None:
        return "not_configured"
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return "ok"
    except Exception:
        return "unavailable"