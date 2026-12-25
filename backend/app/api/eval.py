"""Official evaluation API - exact contract from the Round 2 problem statement. Enabled only when EVAL_API_ENABLED=true.

POST /api/eval/conversations                {"awb", "tms_api_key"} -> {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages  {"text"}               -> {"messages": [{"text"}]}

The second endpoint replies only AFTER the message is fully processed, including any TMS write-back
(the TmsExecutor writes synchronously, with idempotency and lost-response reconciliation).
The evaluator's TMS key is stored encrypted, never logged and never returned.
"""
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.models.conversations import Conversation, Message
from app.models.credentials import TenantCredential
from app.models.enums import Channel, DataSource, MessageDirection
from app.models.shipments import NdrCase
from app.safety.secrets import decrypt_secret, encrypt_secret, tenant_ref_for_key
from app.services.runtime import make_engine, make_tms_client
from app.services.sync import ingest_ndr
from app.services.tms_executor import record_calls
from app.tms.client import CallRecord, TmsAuthError, TmsClient, TmsError, TmsUnavailable

router = APIRouter(prefix="/api/eval", tags=["eval"])


# ---------- exact request / response contract ----------

class EvalMessage(BaseModel):
    text: str


class CreateConversationRequest(BaseModel):
    awb: str
    tms_api_key: str


class CreateConversationResponse(BaseModel):
    conversation_id: str
    messages: list[EvalMessage]


class SendMessageRequest(BaseModel):
    text: str


class SendMessageResponse(BaseModel):
    messages: list[EvalMessage]


# ---------- dependencies (overridable in tests) ----------

ClientFactory = Callable[[str, str, list[CallRecord]], TmsClient]


def get_client_factory(settings: Settings = Depends(get_settings)) -> ClientFactory:
    def factory(api_key: str, tenant_ref: str, calls: list[CallRecord]) -> TmsClient:
        return make_tms_client(
            settings, api_key=api_key, tenant_ref=tenant_ref, call_buffer=calls,
            timeout_seconds=settings.eval_tms_timeout_seconds,
        )
    return factory


def _require_enabled(settings: Settings) -> None:
    if not settings.eval_api_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    if not settings.app_encryption_key or not settings.phone_hash_salt:
        raise HTTPException(status_code=503, detail="Eval API is not configured on this server")


def _tms_http_error(exc: TmsError) -> HTTPException:
    if isinstance(exc, TmsAuthError):
        return HTTPException(status_code=401, detail="The TMS rejected the API key")
    if isinstance(exc, TmsUnavailable):
        return HTTPException(status_code=503, detail="The TMS is temporarily unavailable, please retry")
    return HTTPException(status_code=502, detail=f"TMS error: {exc.error_code or exc.status_code}")


def _store_credential(session: Session, tenant_ref: str, api_key: str, settings: Settings) -> None:
    existing = session.execute(
        select(TenantCredential).where(TenantCredential.tenant_ref == tenant_ref)
    ).scalar_one_or_none()
    if existing is None:
        session.add(TenantCredential(
            tenant_ref=tenant_ref,
            api_key_encrypted=encrypt_secret(api_key, settings.app_encryption_key),
        ))
        session.flush()


def _opening_texts(session: Session, conversation: Conversation) -> list[EvalMessage]:
    first = session.execute(
        select(Message)
        .where(Message.conversation_id == conversation.id, Message.direction == MessageDirection.OUTBOUND)
        .order_by(Message.created_at)
        .limit(1)
    ).scalar_one_or_none()
    return [EvalMessage(text=first.body)] if first else []


# ---------- endpoints ----------

@router.post("/conversations", response_model=CreateConversationResponse)
def create_conversation(
    body: CreateConversationRequest,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    client_factory: ClientFactory = Depends(get_client_factory),
) -> CreateConversationResponse:
    _require_enabled(settings)
    api_key, awb = body.tms_api_key.strip(), body.awb.strip()
    if not api_key or not awb:
        raise HTTPException(status_code=422, detail="awb and tms_api_key are required")

    tenant_ref = tenant_ref_for_key(api_key)
    _store_credential(session, tenant_ref, api_key, settings)
    calls: list[CallRecord] = []
    with client_factory(api_key, tenant_ref, calls) as client:
        try:
            record = client.get_ndr_by_awb(awb)
        except TmsError as exc:
            raise _tms_http_error(exc) from None
        if record is None:
            raise HTTPException(status_code=404, detail="No NDR found for this AWB")

        case, _ = ingest_ndr(
            session, record, data_source=DataSource.TMS, tenant_ref=tenant_ref,
            now=datetime.now(timezone.utc), phone_salt=settings.phone_hash_salt,
        )
        conversation = session.execute(
            select(Conversation).where(Conversation.ndr_case_id == case.id)
        ).scalar_one_or_none()
        if conversation is not None:
            # Same AWB again: return the existing conversation and its opening message (never a second one).
            messages = _opening_texts(session, conversation)
        else:
            engine, _ = make_engine(session, client, settings, call_buffer=calls)
            outbound = engine.start(case, Channel.EVAL_API)
            conversation = session.execute(
                select(Conversation).where(Conversation.ndr_case_id == case.id)
            ).scalar_one_or_none()
            messages = [EvalMessage(text=m.text) for m in outbound]
        record_calls(session, tenant_ref, calls)
        session.commit()

    if conversation is None:
        raise HTTPException(status_code=409, detail="This customer cannot be contacted (opted out or no phone)")
    return CreateConversationResponse(conversation_id=str(conversation.id), messages=messages)


@router.post("/conversations/{conversation_id}/messages", response_model=SendMessageResponse)
def send_message(
    conversation_id: str,
    body: SendMessageRequest,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    client_factory: ClientFactory = Depends(get_client_factory),
) -> SendMessageResponse:
    _require_enabled(settings)
    try:
        conversation_uuid = uuid.UUID(conversation_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Conversation not found") from None

    conversation = session.execute(
        select(Conversation).where(Conversation.id == conversation_uuid).with_for_update()
    ).scalar_one_or_none()
    if conversation is None or conversation.channel != Channel.EVAL_API:
        raise HTTPException(status_code=404, detail="Conversation not found")

    case = session.get(NdrCase, conversation.ndr_case_id)
    credential = session.execute(
        select(TenantCredential).where(TenantCredential.tenant_ref == case.tenant_ref)
    ).scalar_one_or_none()
    if credential is None:
        raise HTTPException(status_code=409, detail="No TMS credentials for this conversation")
    api_key = decrypt_secret(credential.api_key_encrypted, settings.app_encryption_key)

    calls: list[CallRecord] = []
    with client_factory(api_key, case.tenant_ref, calls) as client:
        engine, _ = make_engine(session, client, settings, call_buffer=calls)
        try:
            replies = engine.handle_inbound(conversation, body.text)
        except TmsError as exc:  # e.g. pincode check unavailable after retries
            session.rollback()
            raise _tms_http_error(exc) from None
        record_calls(session, case.tenant_ref, calls)
        session.commit()

    return SendMessageResponse(messages=[EvalMessage(text=r.text) for r in replies])