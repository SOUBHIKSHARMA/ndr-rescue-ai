"""WhatsApp-style customer chat (the customer channel), for demos and role-play.

`POST /api/chat/start` creates a fresh failed delivery in OUR TMS sandbox tenant
(`POST /v1/sandbox/ndr`), ingests it and lets the bot send its opening message. The person then
chats as the customer. Replies go through the same engine, policy and exactly-once TMS write-backs
as everything else, and an operator can take the chat over from the console: their messages show
up here when the page polls.

Only conversations in our own tenant on the simulated channel can be opened here; evaluator
conversations and other tenants are never reachable. A small global limit stops anyone from
flooding the sandbox with new deliveries.
"""
import threading
import time
import uuid
from collections import deque
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.eval import ClientFactory, get_client_factory
from app.config import Settings, get_settings
from app.db import get_session
from app.models.conversations import ContactPreference, Conversation, Message
from app.models.enums import (
    Channel, ConversationMode, ConversationStage, DataSource, MessageDirection, MessageSender, ReasonCode,
)
from app.models.shipments import NdrCase, Shipment
from app.services.runtime import make_engine
from app.services.sync import ingest_ndr
from app.services.tms_executor import record_calls
from app.tms.client import CallRecord, TmsError, TmsValidationError

router = APIRouter(prefix="/api/chat", tags=["customer chat"])

DEMO_CUSTOMER_NAME = "Demo Customer"
MAX_STARTS = 20  # new demo deliveries per window, across everyone
START_WINDOW_SECONDS = 600

_starts: deque[float] = deque()
_starts_lock = threading.Lock()


def _allow_start(now: float) -> bool:
    with _starts_lock:
        while _starts and now - _starts[0] > START_WINDOW_SECONDS:
            _starts.popleft()
        if len(_starts) >= MAX_STARTS:
            return False
        _starts.append(now)
        return True


class StartRequest(BaseModel):
    reason_code: ReasonCode
    language: str = Field(pattern="^(en|hi|hinglish|ta)$")


class ChatMessage(BaseModel):
    id: str
    sender: str  # "customer" | "bot" | "agent"
    text: str
    sent_at: datetime


class ChatState(BaseModel):
    conversation_id: str
    awb: str
    brand: str | None
    reason_code: str
    handled_by: str  # "bot" | "agent"
    closed: bool
    opted_out: bool
    next_attempt_date: date | None
    next_attempt_slot: str | None
    messages: list[ChatMessage]


class SendRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


def _require_ready(settings: Settings) -> None:
    if not settings.customer_chat_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    if not settings.tms_api_key or not settings.tms_tenant_id or not settings.phone_hash_salt:
        raise HTTPException(status_code=503, detail="Customer chat is not configured on this server")


def _sender(message: Message) -> str:
    if message.direction == MessageDirection.INBOUND:
        return "customer"
    return "agent" if message.sender == MessageSender.OPERATOR else "bot"


def _opted_out(session: Session, shipment: Shipment) -> bool:
    if shipment.opted_out:
        return True
    return bool(shipment.customer_phone_hash) and session.execute(
        select(ContactPreference.id).where(ContactPreference.phone_hash == shipment.customer_phone_hash)
    ).first() is not None


def _state(session: Session, conv: Conversation) -> ChatState:
    case = session.get(NdrCase, conv.ndr_case_id)
    shipment = session.get(Shipment, case.shipment_id)
    messages = session.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at, Message.id)
    ).scalars().all()
    return ChatState(
        conversation_id=str(conv.id), awb=shipment.awb, brand=shipment.brand, reason_code=case.reason_code.value,
        handled_by="agent" if conv.mode == ConversationMode.HUMAN else "bot",
        closed=conv.stage == ConversationStage.CLOSED, opted_out=_opted_out(session, shipment),
        next_attempt_date=shipment.next_attempt_date, next_attempt_slot=shipment.next_attempt_slot,
        messages=[
            # The customer sees their own conversation as written (the bot never echoes stored PII).
            ChatMessage(id=str(m.id), sender=_sender(m), text=m.body, sent_at=m.created_at) for m in messages
        ],
    )


def _load(session: Session, settings: Settings, conversation_id: str, *, lock: bool = False) -> Conversation:
    try:
        conv_id = uuid.UUID(conversation_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Chat not found") from None
    query = select(Conversation).where(Conversation.id == conv_id)
    conv = session.execute(query.with_for_update() if lock else query).scalar_one_or_none()
    case = session.get(NdrCase, conv.ndr_case_id) if conv else None
    if (
        conv is None or conv.channel != Channel.SIMULATED or case is None
        or case.data_source != DataSource.TMS or case.tenant_ref != settings.tms_tenant_id
    ):
        raise HTTPException(status_code=404, detail="Chat not found")
    return conv


def _tms_error(exc: TmsError) -> HTTPException:
    return HTTPException(status_code=503, detail="The delivery system is busy. Please try again in a moment.")


@router.post("/start", response_model=ChatState)
def start_chat(
    body: StartRequest,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    client_factory: ClientFactory = Depends(get_client_factory),
) -> ChatState:
    """Create a new failed delivery in our sandbox and return the bot's opening message."""
    _require_ready(settings)
    if not _allow_start(time.monotonic()):
        raise HTTPException(status_code=429, detail="Lots of demo chats were started just now. Try again in a few minutes.")
    calls: list[CallRecord] = []
    with client_factory(settings.tms_api_key, settings.tms_tenant_id, calls) as client:
        try:
            try:
                record = client.create_sandbox_ndr(
                    reason_code=body.reason_code.value, language=body.language,
                    customer_name=DEMO_CUSTOMER_NAME, idempotency_key=f"chat:{uuid.uuid4()}",
                )
            except TmsValidationError:
                # If the sandbox doesn't accept this language code, create the delivery in English;
                # the chosen language is applied locally below either way.
                record = client.create_sandbox_ndr(
                    reason_code=body.reason_code.value, language="en",
                    customer_name=DEMO_CUSTOMER_NAME, idempotency_key=f"chat:{uuid.uuid4()}",
                )
        except TmsError as exc:
            raise _tms_error(exc) from None
        # Each demo chat is a new role-played customer, so it gets its own synthetic number (starting
        # with 5, so it can never be a real Indian mobile; this channel never dials it anyway). The
        # sandbox can hand out the same number again, and one person's STOP must not block every
        # later demo chat.
        demo_phone = f"5{uuid.uuid4().int % 10**9:09d}"
        record = record.model_copy(update={"customer": record.customer.model_copy(update={"phone": demo_phone})})
        case, _ = ingest_ndr(
            session, record, data_source=DataSource.TMS, tenant_ref=settings.tms_tenant_id,
            now=datetime.now(timezone.utc), phone_salt=settings.phone_hash_salt,
        )
        shipment = session.get(Shipment, case.shipment_id)
        shipment.preferred_language = body.language  # the role-player's choice decides the opening language
        conv = session.execute(select(Conversation).where(Conversation.ndr_case_id == case.id)).scalar_one_or_none()
        if conv is None:
            engine, _ = make_engine(session, client, settings, call_buffer=calls)
            engine.start(case, Channel.SIMULATED)
            conv = session.execute(
                select(Conversation).where(Conversation.ndr_case_id == case.id)
            ).scalar_one_or_none()
        record_calls(session, settings.tms_tenant_id, calls)
        session.commit()
    if conv is None:
        raise HTTPException(status_code=409, detail="This demo customer can't be contacted. Start another chat.")
    return _state(session, conv)


@router.get("/{conversation_id}", response_model=ChatState)
def get_chat(
    conversation_id: str,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
) -> ChatState:
    """The whole chat, including any messages an operator sent after taking over."""
    _require_ready(settings)
    return _state(session, _load(session, settings, conversation_id))


@router.post("/{conversation_id}/messages", response_model=ChatState)
def send_message(
    conversation_id: str,
    body: SendRequest,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    client_factory: ClientFactory = Depends(get_client_factory),
) -> ChatState:
    """Send a message as the customer. The bot replies after any TMS write-back has finished."""
    _require_ready(settings)
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Message is empty")
    conv = _load(session, settings, conversation_id, lock=True)
    calls: list[CallRecord] = []
    with client_factory(settings.tms_api_key, settings.tms_tenant_id, calls) as client:
        engine, _ = make_engine(session, client, settings, call_buffer=calls)
        try:
            engine.handle_inbound(conv, text)
        except TmsError as exc:
            session.rollback()
            raise _tms_error(exc) from None
        record_calls(session, settings.tms_tenant_id, calls)
        session.commit()
    return _state(session, conv)
