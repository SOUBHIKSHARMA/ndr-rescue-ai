"""Operational tables: TMS write-back outbox, background jobs, sync/TMS/LLM audit logs, and operators."""
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.common import TimestampMixin, str_enum, uuid_pk
from app.models.enums import DataSource, JobStatus, WritebackAction, WritebackStatus


class Operator(TimestampMixin, Base):
    """An NDR desk user who can log in to the console and take over conversations."""

    __tablename__ = "operators"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")


class TmsWriteback(TimestampMixin, Base):
    """Outbox: every TMS write is recorded here FIRST, with a stable Idempotency-Key, then sent (and retried)."""

    __tablename__ = "tms_writebacks"
    __table_args__ = (
        UniqueConstraint("ndr_case_id", "action", name="uq_tms_writebacks_case_action"),
        Index("ix_tms_writebacks_status_next", "status", "next_attempt_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    ndr_case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ndr_cases.id", ondelete="CASCADE"), nullable=False)
    outcome_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("outcomes.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    data_source: Mapped[DataSource] = mapped_column(str_enum(DataSource, "data_source"), nullable=False)
    action: Mapped[WritebackAction] = mapped_column(str_enum(WritebackAction, "writeback_action"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    request_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[WritebackStatus] = mapped_column(
        str_enum(WritebackStatus, "writeback_status"), nullable=False,
        default=WritebackStatus.PENDING, server_default=WritebackStatus.PENDING.value,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_http_status: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(Text)  # masked, never raw PII
    response_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # non-PII fields only
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Job(TimestampMixin, Base):
    """Background work (sync, reminders, write-back retries), claimed safely with FOR UPDATE SKIP LOCKED."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_run_at", "status", "run_at"),
        Index(
            "uq_jobs_active_dedupe_key", "dedupe_key",
            unique=True, postgresql_where=text("status IN ('QUEUED', 'RUNNING')"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        str_enum(JobStatus, "job_status"), nullable=False,
        default=JobStatus.QUEUED, server_default=JobStatus.QUEUED.value,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    dedupe_key: Mapped[str | None] = mapped_column(String(200))


class SyncRun(Base):
    """One polling run over GET /v1/ndr, with counters for the System Health view."""

    __tablename__ = "sync_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="RUNNING")  # RUNNING/SUCCEEDED/FAILED
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pages_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    records_upserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    new_cases: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    retries: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    rate_limited_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    server_error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)


class TmsCall(Base):
    """One HTTP call to the TMS. Metadata only: never request or response bodies."""

    __tablename__ = "tms_calls"
    __table_args__ = (Index("ix_tms_calls_tenant_time", "tenant_ref", "occurred_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    endpoint_name: Mapped[str] = mapped_column(String(64), nullable=False)  # e.g. ndr.list, shipment.reattempt
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer)  # None = no response (timeout / connection lost)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    rate_limited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class LlmCall(Base):
    """One Claude API call. Prompts are stored MASKED only; cost is computed from token counts."""

    __tablename__ = "llm_calls"

    id: Mapped[uuid.UUID] = uuid_pk()
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), index=True
    )
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)  # INTERPRET / COMPOSE
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_masked: Mapped[str | None] = mapped_column(Text)
    response_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    tool_name: Mapped[str | None] = mapped_column(String(64))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # OK/INVALID_OUTPUT/TIMEOUT/ERROR/FALLBACK
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)