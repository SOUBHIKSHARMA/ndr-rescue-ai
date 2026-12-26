"""Conversations with customers, their messages, structured outcomes and the STOP opt-out registry."""
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.common import TimestampMixin, monotonic_utcnow, str_enum, uuid_pk
from app.models.enums import (
    Channel, ConversationMode, ConversationStage, DecisionSource, Language, MessageDirection,
    MessageSender, OutcomeStatus, OutcomeType, ResponseKind,
)


class Conversation(TimestampMixin, Base):
    """The chat with a customer about one NDR case."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("reminder_count BETWEEN 0 AND 1", name="reminder_count_max_one"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    ndr_case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ndr_cases.id", ondelete="CASCADE"), nullable=False, unique=True  # one conversation per case
    )
    channel: Mapped[Channel] = mapped_column(str_enum(Channel, "channel"), nullable=False)
    language: Mapped[Language | None] = mapped_column(str_enum(Language, "language"))
    mode: Mapped[ConversationMode] = mapped_column(
        str_enum(ConversationMode, "conversation_mode"), nullable=False,
        default=ConversationMode.AI, server_default=ConversationMode.AI.value,
    )
    stage: Mapped[ConversationStage] = mapped_column(
        str_enum(ConversationStage, "conversation_stage"), nullable=False,
        default=ConversationStage.OPENING_SENT, server_default=ConversationStage.OPENING_SENT.value,
    )
    context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    assigned_operator_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operators.id", ondelete="SET NULL"))
    reminder_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    abuse_strikes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_outbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(Base):
    """One message in or out. body = original (console only); body_masked = what prompts and logs may see."""

    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_conversation_time", "conversation_id", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    direction: Mapped[MessageDirection] = mapped_column(str_enum(MessageDirection, "message_direction"), nullable=False)
    sender: Mapped[MessageSender] = mapped_column(str_enum(MessageSender, "message_sender"), nullable=False)
    operator_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operators.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    body_masked: Mapped[str | None] = mapped_column(Text)
    language: Mapped[Language | None] = mapped_column(str_enum(Language, "language"))
    response_kind: Mapped[ResponseKind | None] = mapped_column(str_enum(ResponseKind, "response_kind"))
    template_key: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=monotonic_utcnow, server_default=func.now(), nullable=False
    )


class Outcome(TimestampMixin, Base):
    """A structured result for a case. Many may be proposed; at most ONE may ever be committed per case."""

    __tablename__ = "outcomes"
    __table_args__ = (
        Index(
            "uq_outcomes_one_committed_per_case", "ndr_case_id",
            unique=True, postgresql_where=text("status = 'COMMITTED'"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    ndr_case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ndr_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[OutcomeType] = mapped_column(str_enum(OutcomeType, "outcome_type"), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    source: Mapped[DecisionSource] = mapped_column(str_enum(DecisionSource, "decision_source"), nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    status: Mapped[OutcomeStatus] = mapped_column(
        str_enum(OutcomeStatus, "outcome_status"), nullable=False,
        default=OutcomeStatus.PROPOSED, server_default=OutcomeStatus.PROPOSED.value,
    )
    policy_decision: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # which rules passed/failed
    decided_by_operator_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("operators.id", ondelete="SET NULL"))


class ContactPreference(TimestampMixin, Base):
    """STOP registry, keyed by a salted hash of the phone number. Checked before every outbound message."""

    __tablename__ = "contact_preferences"

    id: Mapped[uuid.UUID] = uuid_pk()
    phone_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    opted_out_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    keyword_matched: Mapped[str | None] = mapped_column(String(64))
    tms_opt_out_synced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")