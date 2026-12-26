"""Shared column helpers used by every model."""
import threading
import uuid
from datetime import datetime, timedelta, timezone
from enum import StrEnum

from sqlalchemy import DateTime, Enum, func
from sqlalchemy.orm import Mapped, mapped_column


_clock_lock = threading.Lock()
_last_timestamp = datetime.min.replace(tzinfo=timezone.utc)


def monotonic_utcnow() -> datetime:
    """Current UTC time, strictly increasing within this process.

    Rows saved in one request would otherwise share the transaction's now() and could be shown out of
    order (e.g. the bot's reply above the customer's message). Used as the Python-side default.
    """
    global _last_timestamp
    with _clock_lock:
        now = datetime.now(timezone.utc)
        if now <= _last_timestamp:
            now = _last_timestamp + timedelta(microseconds=1)
        _last_timestamp = now
        return now


def uuid_pk() -> Mapped[uuid.UUID]:
    """Random UUID primary key: safe to expose in URLs, no guessable sequence."""
    return mapped_column(primary_key=True, default=uuid.uuid4)


def str_enum(enum_cls: type[StrEnum], name: str) -> Enum:
    """Store an enum as plain text plus a CHECK constraint (easier to migrate than native Postgres enums)."""
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda members: [member.value for member in members],
    )


class TimestampMixin:
    """Adds created_at / updated_at, filled in by the database itself."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )