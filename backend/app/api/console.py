"""Operations console API (S9): login, live shipment list, conversation view, human takeover, metrics.

Every endpoint except /auth/login needs `Authorization: Bearer <token>`.
Customer PII is masked in every response (names, phones, addresses, pincodes). Message text is the
masked copy (`body_masked`), so even the public demo login never reveals customer details.
Operators can never message a customer who sent STOP, and their messages pass the same
no-refund / no-discount guard as the bot's.
"""
import hashlib
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, case as sql_case, func, select, true
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_session
from app.models.conversations import ContactPreference, Conversation, Message, Outcome
from app.models.enums import (
    CaseStatus, ConversationMode, DataSource, EventActor, JobStatus, MessageDirection,
    MessageSender, OutcomeStatus, OutcomeType, ReasonCode, ResponseKind, WritebackAction, WritebackStatus,
)
from app.models.ops import Job, Operator, TmsWriteback
from app.models.shipments import NdrCase, Shipment, ShipmentEvent
from app.safety.guard import outbound_violations
from app.safety.passwords import hash_password, verify_password
from app.safety.pii import mask_text
from app.safety.session_tokens import issue_token, read_token
from app.services.timeline import add_event

router = APIRouter(prefix="/api/console", tags=["console"])

RESCUE_ACTIONS = (WritebackAction.REATTEMPT, WritebackAction.ADDRESS, WritebackAction.PAYMENT_MODE)
# Outcomes that settle a case. No-reply, abusive and escalated are hand-offs to people, not resolutions.
RESOLVING_OUTCOMES = (
    OutcomeType.RESCHEDULE, OutcomeType.ADDRESS_UPDATE, OutcomeType.PREPAID_SWITCH, OutcomeType.RTO,
    OutcomeType.OPTED_OUT,
)
SLA = timedelta(minutes=30)
CONFIRMED_WRITES = (WritebackStatus.SUCCEEDED, WritebackStatus.SIMULATED)
SAFE_OUTCOME_KEYS = {"date", "slot", "reason", "mode", "keyword"}  # never address lines or pincodes
MAX_OPERATOR_MESSAGE = 1000


# ---------------------------------------------------------------- auth helpers

def session_secret(settings: Settings) -> str | None:
    """The token-signing secret: explicit setting, else derived from APP_ENCRYPTION_KEY (never returned)."""
    if settings.console_session_secret:
        return settings.console_session_secret
    if settings.app_encryption_key:
        return hashlib.sha256(f"ndr-console-session:{settings.app_encryption_key}".encode()).hexdigest()
    return None


def seed_demo_operator(session: Session, settings: Settings) -> None:
    """Create (or repair) the demo operator listed in the README so the console always has a test login."""
    if not settings.console_demo_enabled:
        return
    email = settings.console_demo_email.strip().lower()
    operator = session.execute(select(Operator).where(Operator.email == email)).scalar_one_or_none()
    if operator is None:
        session.add(Operator(
            name=settings.console_demo_name, email=email,
            password_hash=hash_password(settings.console_demo_password), is_active=True,
        ))
    elif not verify_password(settings.console_demo_password, operator.password_hash) or not operator.is_active:
        operator.password_hash = hash_password(settings.console_demo_password)
        operator.is_active = True
    session.commit()


def current_operator(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
) -> Operator:
    secret = session_secret(settings)
    if secret is None:
        raise HTTPException(status_code=503, detail="Console is not configured on this server")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Please log in")
    operator_id = read_token(authorization[7:].strip(), secret)
    try:
        operator = session.get(Operator, uuid.UUID(operator_id)) if operator_id else None
    except ValueError:
        operator = None
    if operator is None or not operator.is_active:
        raise HTTPException(status_code=401, detail="Session expired, please log in again")
    return operator


# ---------------------------------------------------------------- masking helpers

def _mask_phone(last4: str | None) -> str | None:
    return f"••••••{last4}" if last4 else None


def _mask_name(name: str | None) -> str | None:
    name = (name or "").strip()
    return f"{name[0].upper()}•••" if name else None


def _mask_pincode(pincode: str | None) -> str | None:
    return f"{pincode[:2]}••••" if pincode and len(pincode) >= 2 else None


def _known_pii(shipment: Shipment) -> dict[str, str]:
    return {
        "<NAME>": shipment.customer_name or "",
        "<PHONE>": shipment.customer_phone or "",
        "<ADDRESS>": shipment.address_line1 or "",
        "<PINCODE>": shipment.address_pincode or "",
    }


def _scope_label(case: NdrCase, settings: Settings) -> str:
    if settings.tms_tenant_id and case.tenant_ref == settings.tms_tenant_id:
        return "ours"
    return "eval" if case.tenant_ref.startswith("k_") else "other"


def _scope_filter(scope: str, settings: Settings):
    if scope == "ours":
        return NdrCase.tenant_ref == (settings.tms_tenant_id or "")
    if scope == "eval":
        return func.left(NdrCase.tenant_ref, 2) == "k_"
    return true()


# ---------------------------------------------------------------- response models

class OperatorOut(BaseModel):
    id: str
    name: str
    email: str


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    token: str
    expires_in_seconds: int
    operator: OperatorOut


class Metrics(BaseModel):
    scope: str
    total_cases: int
    contacted: int
    contacted_pct: float
    contacted_within_sla: int
    sla_pct: float
    sla_from_attempt_pct: float
    resolved: int
    resolved_pct: float
    rescued: int
    rescued_pct: float
    avg_resolution_minutes: float | None
    needs_attention: int
    human_active: int
    by_status: dict[str, int]
    by_outcome: dict[str, int]
    generated_at: datetime


class ShipmentRow(BaseModel):
    case_id: str
    awb: str
    brand: str | None
    reason_code: str
    status: str
    attention_reason: str | None
    mode: str | None
    stage: str | None
    language: str | None
    outcome_type: str | None
    next_attempt_date: date | None
    next_attempt_slot: str | None
    phone_masked: str | None
    scope: str
    attempted_at: datetime | None
    first_contact_at: datetime | None
    resolved_at: datetime | None
    last_activity_at: datetime | None


class ShipmentPage(BaseModel):
    items: list[ShipmentRow]
    page: int
    per_page: int
    total: int


class MessageOut(BaseModel):
    id: str
    direction: str
    sender: str
    text: str
    response_kind: str | None
    created_at: datetime


class ConversationOut(BaseModel):
    id: str
    channel: str
    mode: str
    stage: str
    language: str | None
    reminder_count: int
    assigned_operator: str | None
    messages: list[MessageOut]


class EventOut(BaseModel):
    type: str
    actor: str
    data: dict[str, Any] | None
    occurred_at: datetime


class WritebackOut(BaseModel):
    action: str
    status: str
    attempts: int
    last_http_status: int | None
    idempotency_key: str
    created_at: datetime
    completed_at: datetime | None


class CaseDetail(BaseModel):
    case_id: str
    ndr_id: str
    awb: str
    brand: str | None
    scope: str
    reason_code: str
    courier_remark: str | None
    status: str
    attention_reason: str | None
    attempted_at: datetime | None
    sla_deadline_at: datetime | None
    first_contact_at: datetime | None
    first_response_at: datetime | None
    resolved_at: datetime | None
    tms_status: str | None
    payment_mode: str | None
    cod_amount: int | None
    next_attempt_date: date | None
    next_attempt_slot: str | None
    opted_out: bool
    customer_name_masked: str | None
    phone_masked: str | None
    city: str | None
    pincode_masked: str | None
    preferred_language: str | None
    outcome_type: str | None
    outcome_details: dict[str, Any]
    conversation: ConversationOut | None
    writebacks: list[WritebackOut]
    timeline: list[EventOut]


class OperatorMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_OPERATOR_MESSAGE)


# ---------------------------------------------------------------- auth endpoints

@router.post("/auth/login", response_model=LoginResponse)
def login(
    body: LoginRequest,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
) -> LoginResponse:
    secret = session_secret(settings)
    if secret is None:
        raise HTTPException(status_code=503, detail="Console is not configured on this server")
    operator = session.execute(
        select(Operator).where(Operator.email == body.email.strip().lower())
    ).scalar_one_or_none()
    if operator is None or not operator.is_active or not verify_password(body.password, operator.password_hash):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    ttl = settings.console_session_hours * 3600
    return LoginResponse(
        token=issue_token(str(operator.id), secret, ttl),
        expires_in_seconds=ttl,
        operator=OperatorOut(id=str(operator.id), name=operator.name, email=operator.email),
    )


@router.get("/auth/me", response_model=OperatorOut)
def me(operator: Operator = Depends(current_operator)) -> OperatorOut:
    return OperatorOut(id=str(operator.id), name=operator.name, email=operator.email)


# ---------------------------------------------------------------- metrics

def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


@router.get("/metrics", response_model=Metrics)
def metrics(
    scope: str = Query("all", pattern="^(all|ours|eval)$"),
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    _: Operator = Depends(current_operator),
) -> Metrics:
    base = and_(NdrCase.data_source == DataSource.TMS, _scope_filter(scope, settings))

    committed = select(Outcome.ndr_case_id).where(
        Outcome.status == OutcomeStatus.COMMITTED, Outcome.type.in_(RESOLVING_OUTCOMES)
    )
    # The 30-minute clock starts when the failed-delivery report reaches us (or at the attempt, if later):
    # sandbox NDRs carry historical attempt times from before we could possibly have seen them.
    sla_deadline = func.greatest(
        func.coalesce(NdrCase.sla_deadline_at, NdrCase.created_at + SLA), NdrCase.created_at + SLA
    )
    sla_from_attempt = NdrCase.first_contact_at <= NdrCase.sla_deadline_at
    rescued_cases = select(TmsWriteback.ndr_case_id).where(
        TmsWriteback.action.in_(RESCUE_ACTIONS), TmsWriteback.status.in_(CONFIRMED_WRITES)
    )
    row = session.execute(
        select(
            func.count(NdrCase.id),
            func.count(NdrCase.first_contact_at),
            func.count(sql_case((NdrCase.first_contact_at <= sla_deadline, 1))),
            func.count(sql_case((sla_from_attempt, 1))),
            func.count(sql_case((NdrCase.id.in_(committed), 1))),
            func.count(sql_case((NdrCase.id.in_(rescued_cases), 1))),
            func.count(NdrCase.attention_reason),
            func.avg(sql_case((
                and_(NdrCase.id.in_(committed), NdrCase.resolved_at.is_not(None), NdrCase.first_contact_at.is_not(None)),
                func.extract("epoch", NdrCase.resolved_at - NdrCase.first_contact_at),
            ))),
        ).where(base)
    ).one()
    total, contacted, within_sla, within_attempt_sla, resolved, rescued, attention, avg_seconds = row

    human_active = session.execute(
        select(func.count(Conversation.id))
        .join(NdrCase, NdrCase.id == Conversation.ndr_case_id)
        .where(base, Conversation.mode == ConversationMode.HUMAN, Conversation.closed_at.is_(None))
    ).scalar_one()
    by_status = dict(session.execute(
        select(NdrCase.status, func.count(NdrCase.id)).where(base).group_by(NdrCase.status)
    ).all())
    by_outcome = dict(session.execute(
        select(Outcome.type, func.count(Outcome.id))
        .join(NdrCase, NdrCase.id == Outcome.ndr_case_id)
        .where(base, Outcome.status == OutcomeStatus.COMMITTED)
        .group_by(Outcome.type)
    ).all())

    return Metrics(
        scope=scope,
        total_cases=total,
        contacted=contacted,
        contacted_pct=_pct(contacted, total),
        contacted_within_sla=within_sla,
        sla_pct=_pct(within_sla, contacted),
        sla_from_attempt_pct=_pct(within_attempt_sla, contacted),
        resolved=resolved,
        resolved_pct=_pct(resolved, contacted),
        rescued=rescued,
        rescued_pct=_pct(rescued, contacted),
        avg_resolution_minutes=round(float(avg_seconds) / 60, 1) if avg_seconds is not None else None,
        needs_attention=attention,
        human_active=human_active,
        by_status={str(k.value if hasattr(k, "value") else k): v for k, v in by_status.items()},
        by_outcome={str(k.value if hasattr(k, "value") else k): v for k, v in by_outcome.items()},
        generated_at=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------- shipment list

@router.get("/shipments", response_model=ShipmentPage)
def list_shipments(
    scope: str = Query("all", pattern="^(all|ours|eval)$"),
    status: CaseStatus | None = None,
    reason: ReasonCode | None = None,
    attention: bool = False,
    mode: ConversationMode | None = None,
    q: str | None = Query(None, max_length=64),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    _: Operator = Depends(current_operator),
) -> ShipmentPage:
    filters = [NdrCase.data_source == DataSource.TMS, _scope_filter(scope, settings)]
    if status is not None:
        filters.append(NdrCase.status == status)
    if reason is not None:
        filters.append(NdrCase.reason_code == reason)
    if attention:
        filters.append(NdrCase.attention_reason.is_not(None))
    if mode is not None:
        filters.append(Conversation.mode == mode)
    if q and q.strip():
        filters.append(Shipment.awb.ilike(f"%{q.strip()}%"))

    joined = (
        select(NdrCase, Shipment, Conversation, Outcome.type)
        .join(Shipment, Shipment.id == NdrCase.shipment_id)
        .outerjoin(Conversation, Conversation.ndr_case_id == NdrCase.id)
        .outerjoin(Outcome, and_(Outcome.ndr_case_id == NdrCase.id, Outcome.status == OutcomeStatus.COMMITTED))
        .where(*filters)
    )
    total = session.execute(select(func.count()).select_from(joined.subquery())).scalar_one()
    last_activity = func.coalesce(Conversation.updated_at, NdrCase.updated_at)
    rows = session.execute(
        joined.order_by(last_activity.desc(), NdrCase.id).offset((page - 1) * per_page).limit(per_page)
    ).all()

    items = [
        ShipmentRow(
            case_id=str(c.id), awb=s.awb, brand=s.brand, reason_code=c.reason_code.value, status=c.status.value,
            attention_reason=c.attention_reason.value if c.attention_reason else None,
            mode=conv.mode.value if conv else None, stage=conv.stage.value if conv else None,
            language=conv.language.value if conv and conv.language else None,
            outcome_type=otype.value if otype else None,
            next_attempt_date=s.next_attempt_date, next_attempt_slot=s.next_attempt_slot,
            phone_masked=_mask_phone(s.phone_last4), scope=_scope_label(c, settings),
            attempted_at=c.attempted_at, first_contact_at=c.first_contact_at, resolved_at=c.resolved_at,
            last_activity_at=conv.updated_at if conv else c.updated_at,
        )
        for c, s, conv, otype in rows
    ]
    return ShipmentPage(items=items, page=page, per_page=per_page, total=total)


# ---------------------------------------------------------------- case detail

def _load_case(session: Session, case_id: str) -> NdrCase:
    try:
        case = session.get(NdrCase, uuid.UUID(case_id))
    except ValueError:
        case = None
    if case is None or case.data_source != DataSource.TMS:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


def _conversation_out(session: Session, conv: Conversation, shipment: Shipment) -> ConversationOut:
    messages = session.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at, Message.id)
    ).scalars().all()
    operator = session.get(Operator, conv.assigned_operator_id) if conv.assigned_operator_id else None
    known = _known_pii(shipment)
    return ConversationOut(
        id=str(conv.id), channel=conv.channel.value, mode=conv.mode.value, stage=conv.stage.value,
        language=conv.language.value if conv.language else None, reminder_count=conv.reminder_count,
        assigned_operator=operator.name if operator else None,
        messages=[
            MessageOut(
                id=str(m.id), direction=m.direction.value, sender=m.sender.value,
                text=m.body_masked if m.body_masked is not None else mask_text(m.body, known),
                response_kind=m.response_kind.value if m.response_kind else None, created_at=m.created_at,
            )
            for m in messages
        ],
    )


def _case_detail(session: Session, case: NdrCase, settings: Settings) -> CaseDetail:
    shipment = session.get(Shipment, case.shipment_id)
    conv = session.execute(select(Conversation).where(Conversation.ndr_case_id == case.id)).scalar_one_or_none()
    outcome = session.execute(
        select(Outcome).where(Outcome.ndr_case_id == case.id, Outcome.status == OutcomeStatus.COMMITTED)
    ).scalar_one_or_none()
    writebacks = session.execute(
        select(TmsWriteback).where(TmsWriteback.ndr_case_id == case.id).order_by(TmsWriteback.created_at)
    ).scalars().all()
    events = session.execute(
        select(ShipmentEvent).where(ShipmentEvent.shipment_id == shipment.id)
        .order_by(ShipmentEvent.occurred_at, ShipmentEvent.id)
    ).scalars().all()
    return CaseDetail(
        case_id=str(case.id), ndr_id=case.ndr_id, awb=shipment.awb, brand=shipment.brand,
        scope=_scope_label(case, settings), reason_code=case.reason_code.value,
        courier_remark=mask_text(case.courier_remark, _known_pii(shipment)) if case.courier_remark else None,
        status=case.status.value, attention_reason=case.attention_reason.value if case.attention_reason else None,
        attempted_at=case.attempted_at, sla_deadline_at=case.sla_deadline_at,
        first_contact_at=case.first_contact_at, first_response_at=case.first_response_at,
        resolved_at=case.resolved_at, tms_status=shipment.tms_status, payment_mode=shipment.payment_mode,
        cod_amount=shipment.cod_amount, next_attempt_date=shipment.next_attempt_date,
        next_attempt_slot=shipment.next_attempt_slot, opted_out=shipment.opted_out,
        customer_name_masked=_mask_name(shipment.customer_name), phone_masked=_mask_phone(shipment.phone_last4),
        city=shipment.address_city, pincode_masked=_mask_pincode(shipment.address_pincode),
        preferred_language=shipment.preferred_language,
        outcome_type=outcome.type.value if outcome else None,
        outcome_details={k: v for k, v in (outcome.payload or {}).items() if k in SAFE_OUTCOME_KEYS} if outcome else {},
        conversation=_conversation_out(session, conv, shipment) if conv else None,
        writebacks=[
            WritebackOut(
                action=w.action.value, status=w.status.value, attempts=w.attempts,
                last_http_status=w.last_http_status, idempotency_key=w.idempotency_key,
                created_at=w.created_at, completed_at=w.completed_at,
            )
            for w in writebacks
        ],
        timeline=[
            EventOut(type=e.type, actor=e.actor.value, data=e.data, occurred_at=e.occurred_at) for e in events
        ],
    )


@router.get("/cases/{case_id}", response_model=CaseDetail)
def case_detail(
    case_id: str,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    _: Operator = Depends(current_operator),
) -> CaseDetail:
    return _case_detail(session, _load_case(session, case_id), settings)


# ---------------------------------------------------------------- human takeover

def _locked_conversation(session: Session, case: NdrCase) -> Conversation:
    conv = session.execute(
        select(Conversation).where(Conversation.ndr_case_id == case.id).with_for_update()
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=409, detail="This shipment has no conversation yet")
    return conv


def _is_opted_out(session: Session, shipment: Shipment) -> bool:
    if shipment.opted_out:
        return True
    if not shipment.customer_phone_hash:
        return False
    return session.execute(
        select(ContactPreference.id).where(ContactPreference.phone_hash == shipment.customer_phone_hash)
    ).first() is not None


@router.post("/cases/{case_id}/takeover", response_model=CaseDetail)
def takeover(
    case_id: str,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    operator: Operator = Depends(current_operator),
) -> CaseDetail:
    """Pause the bot and hand the conversation to this operator. The pending reminder is cancelled."""
    case = _load_case(session, case_id)
    conv = _locked_conversation(session, case)
    if conv.mode != ConversationMode.HUMAN or conv.assigned_operator_id != operator.id:
        conv.mode = ConversationMode.HUMAN
        conv.assigned_operator_id = operator.id
        for job in session.execute(
            select(Job).where(Job.dedupe_key == f"reminder:{conv.id}", Job.status == JobStatus.QUEUED)
        ).scalars():
            job.status = JobStatus.CANCELLED
        previous_attention = case.attention_reason
        case.attention_reason = None
        case.attention_since = None
        add_event(
            session, case.shipment_id, "OPERATOR_TAKEOVER", EventActor.OPERATOR, ndr_case_id=case.id,
            actor_id=str(operator.id),
            data={"cleared_attention": previous_attention.value if previous_attention else None},
        )
    session.commit()
    return _case_detail(session, case, settings)


@router.post("/cases/{case_id}/release", response_model=CaseDetail)
def release(
    case_id: str,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    operator: Operator = Depends(current_operator),
) -> CaseDetail:
    """Give the conversation back to the bot. It answers the customer's next message."""
    case = _load_case(session, case_id)
    conv = _locked_conversation(session, case)
    if conv.mode == ConversationMode.HUMAN:
        conv.mode = ConversationMode.AI
        conv.assigned_operator_id = None
        add_event(session, case.shipment_id, "OPERATOR_RELEASE", EventActor.OPERATOR, ndr_case_id=case.id,
                  actor_id=str(operator.id))
    session.commit()
    return _case_detail(session, case, settings)


@router.post("/cases/{case_id}/messages", response_model=CaseDetail)
def operator_message(
    case_id: str,
    body: OperatorMessageRequest,
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_session),
    operator: Operator = Depends(current_operator),
) -> CaseDetail:
    """Send a message as the operator. Only after takeover; never after STOP; no refunds or discounts."""
    case = _load_case(session, case_id)
    conv = _locked_conversation(session, case)
    shipment = session.get(Shipment, case.shipment_id)
    if conv.mode != ConversationMode.HUMAN:
        raise HTTPException(status_code=409, detail="Take over the conversation before sending a message")
    if _is_opted_out(session, shipment):
        raise HTTPException(status_code=409, detail="The customer sent STOP. No further messages can be sent")
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Message is empty")
    violations = outbound_violations(text)
    if violations:
        raise HTTPException(
            status_code=422,
            detail="Refunds, discounts and free delivery cannot be offered. Remove: " + ", ".join(violations),
        )
    now = datetime.now(timezone.utc)
    session.add(Message(
        conversation_id=conv.id, direction=MessageDirection.OUTBOUND, sender=MessageSender.OPERATOR,
        operator_id=operator.id, body=text, body_masked=mask_text(text, _known_pii(shipment)),
        language=conv.language, response_kind=ResponseKind.OPERATOR,
    ))
    conv.last_outbound_at = now
    add_event(session, case.shipment_id, "MESSAGE_OUT", EventActor.OPERATOR, ndr_case_id=case.id,
              actor_id=str(operator.id), data={"response_kind": ResponseKind.OPERATOR.value})
    session.commit()
    return _case_detail(session, case, settings)