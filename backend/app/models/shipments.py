"""Shipments, NDR cases (one per failed delivery attempt) and the append-only shipment timeline."""
import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.models.common import TimestampMixin, monotonic_utcnow, str_enum, uuid_pk
from app.models.enums import AttentionReason, CaseStatus, DataSource, EventActor, ReasonCode


class Shipment(TimestampMixin, Base):
    """One parcel, identified by its AWB within a TMS tenant. Mirrors the TMS shipment summary."""

    __tablename__ = "shipments"
    __table_args__ = (
        UniqueConstraint("data_source", "tenant_ref", "awb", name="uq_shipments_source_tenant_awb"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    data_source: Mapped[DataSource] = mapped_column(str_enum(DataSource, "data_source"), nullable=False)
    tenant_ref: Mapped[str] = mapped_column(String(64), nullable=False)  # tenant id or key hash, NEVER the key
    awb: Mapped[str] = mapped_column(String(64), nullable=False)
    brand: Mapped[str | None] = mapped_column(String(120))

    # Mirrors of the TMS shipment summary (verified fields in docs/tms-contract.md)
    tms_status: Mapped[str | None] = mapped_column(String(64))
    payment_mode: Mapped[str | None] = mapped_column(String(32))
    cod_amount: Mapped[int | None] = mapped_column(Integer)
    payment_link: Mapped[str | None] = mapped_column(Text)
    opted_out: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    next_attempt_date: Mapped[date | None] = mapped_column(Date)
    next_attempt_slot: Mapped[str | None] = mapped_column(String(16))

    # PII: never logged, never sent to an LLM
    customer_name: Mapped[str | None] = mapped_column(String(200))
    customer_phone: Mapped[str | None] = mapped_column(String(32))
    customer_phone_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    phone_last4: Mapped[str | None] = mapped_column(String(4), index=True)
    preferred_language: Mapped[str | None] = mapped_column(String(16))
    address_line1: Mapped[str | None] = mapped_column(Text)
    address_landmark: Mapped[str | None] = mapped_column(Text)
    address_city: Mapped[str | None] = mapped_column(String(120))
    address_pincode: Mapped[str | None] = mapped_column(String(10))

    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    ndr_cases: Mapped[list["NdrCase"]] = relationship(back_populates="shipment")


class NdrCase(TimestampMixin, Base):
    """One failed delivery attempt. A shipment can fail more than once; each failure is its own case."""

    __tablename__ = "ndr_cases"
    __table_args__ = (
        UniqueConstraint("data_source", "tenant_ref", "ndr_id", name="uq_ndr_cases_source_tenant_ndr"),
        Index("ix_ndr_cases_source_status", "data_source", "status"),
        Index("ix_ndr_cases_attention", "attention_reason", postgresql_where=text("attention_reason IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    shipment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source: Mapped[DataSource] = mapped_column(str_enum(DataSource, "data_source"), nullable=False)
    tenant_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    ndr_id: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_no: Mapped[int | None] = mapped_column(Integer)
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason_code: Mapped[ReasonCode] = mapped_column(str_enum(ReasonCode, "reason_code"), nullable=False)
    courier_remark: Mapped[str | None] = mapped_column(Text)

    status: Mapped[CaseStatus] = mapped_column(
        str_enum(CaseStatus, "case_status"), nullable=False, default=CaseStatus.NEW, server_default=CaseStatus.NEW.value
    )
    attention_reason: Mapped[AttentionReason | None] = mapped_column(str_enum(AttentionReason, "attention_reason"))
    attention_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    sla_deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # attempted_at + 30 min
    first_contact_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    shipment: Mapped[Shipment] = relationship(back_populates="ndr_cases")


class ShipmentEvent(Base):
    """Append-only timeline: every meaningful thing that happens to a shipment. Never updated or deleted."""

    __tablename__ = "shipment_events"
    __table_args__ = (Index("ix_shipment_events_shipment_time", "shipment_id", "occurred_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    shipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False)
    ndr_case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ndr_cases.id", ondelete="SET NULL"))
    type: Mapped[str] = mapped_column(String(64), nullable=False)  # e.g. NDR_RECEIVED, MESSAGE_OUT, WRITEBACK_SUCCEEDED
    actor: Mapped[EventActor] = mapped_column(str_enum(EventActor, "event_actor"), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(64))
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # small and PII-free only
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=monotonic_utcnow, server_default=func.now(), nullable=False
    )