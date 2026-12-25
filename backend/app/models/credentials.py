"""Encrypted TMS API keys for tenants other than our own (supplied through the eval API)."""
import uuid

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.common import TimestampMixin, uuid_pk


class TenantCredential(TimestampMixin, Base):
    __tablename__ = "tenant_credentials"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_ref: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)  # hash label, never the key
    api_key_encrypted: Mapped[str] = mapped_column(Text, nullable=False)  # Fernet token, never plain text