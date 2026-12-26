"""Synthetic tests for the deterministic conversation engine, safety guards, and jobs."""
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.agent.language import detect_language
from app.agent.templates import TEMPLATES
from app.config import Settings
from app.models.conversations import ContactPreference, Conversation, Outcome
from app.models.enums import (
    AttentionReason, CaseStatus, Channel, ConversationMode, DataSource,
    Language, OutcomeStatus, OutcomeType, ReasonCode, ResponseKind,
)
from app.models.shipments import NdrCase, Shipment
from app.policy.rules import validate_reattempt
from app.safety.guard import outbound_violations
from app.safety.optout import is_stop
from app.safety.pii import PiiMaskingFilter, hash_phone, mask_text
from app.services.conversation_engine import ConversationEngine
from app.services.executors import SimulatedExecutor
from app.services.jobs import run_due_jobs
from app.tms.contracts import PincodeResult

IST = ZoneInfo("Asia/Kolkata")
MON_10AM = datetime(2026, 12, 21, 10, 0, tzinfo=IST)
SALT = "engine-test-salt"


def _fake_pincode(pin: str) -> PincodeResult:
    if pin == "560001":
        return PincodeResult(pincode=pin, valid=True, serviceable=False)
    return PincodeResult(pincode=pin, valid=True, serviceable=True)


def _make_case(
    db_session,
    *,
    awb: str,
    reason: ReasonCode = ReasonCode.CUSTOMER_NOT_REACHABLE,
    pref_lang: str | None = "en",
    phone: str = "9876500001",
    city: str = "Bengaluru",
) -> NdrCase:
    ship = Shipment(
        data_source=DataSource.DEMO,
        tenant_ref="demo-tenant",
        awb=awb,
        brand="TestBrand",
        payment_mode="COD",
        cod_amount=799,
        customer_name="Demo Buyer",
        customer_phone=phone,
        customer_phone_hash=hash_phone(phone, SALT) if phone else None,
        preferred_language=pref_lang,
        address_line1="1 Old Rd",
        address_city=city,
        address_pincode="560034",
    )
    db_session.add(ship)
    db_session.flush()
    case = NdrCase(
        shipment_id=ship.id,
        data_source=DataSource.DEMO,
        tenant_ref="demo-tenant",
        ndr_id=f"NDR-{awb}",
        attempt_no=1,
        attempted_at=MON_10AM - timedelta(minutes=10),
        reason_code=reason,
        status=CaseStatus.NEW,
    )
    db_session.add(case)
    db_session.flush()
    return case


def _make_engine(db_session, *, now=MON_10AM, executor=None):
    ex = executor or SimulatedExecutor()
    settings = Settings(reminder_delay_minutes=60, handoff_delay_minutes=60)
    eng = ConversationEngine(
        db_session,
        pincode_checker=_fake_pincode,
        executor=ex,
        clock=lambda: now,
        settings=settings,
    )
    return eng, ex


def _get_conv(db_session, case: NdrCase) -> Conversation:
    return db_session.execute(select(Conversation).where(Conversation.ndr_case_id == case.id)).scalar_one()


def _committed(db_session, case: NdrCase) -> Outcome | None:
    return db_session.execute(
        select(Outcome).where(Outcome.ndr_case_id == case.id, Outcome.status == OutcomeStatus.COMMITTED)
    ).scalar_one_or_none()


@pytest.mark.parametrize(
    "reason",
    [
        ReasonCode.CUSTOMER_NOT_REACHABLE,
        ReasonCode.ADDRESS_ISSUE,
        ReasonCode.FUTURE_DELIVERY_REQUESTED,
        ReasonCode.CUSTOMER_REFUSED,
        ReasonCode.COD_NOT_READY,
    ],
)
@pytest.mark.parametrize("pref,expected", [("en", Language.EN), ("hi", Language.HI), ("ta", Language.TA), (None, Language.EN)])
def test_opening_templates_by_reason_and_language_no_pii(db_session, reason, pref, expected):
    case = _make_case(db_session, awb=f"OP-{reason.value}-{pref}", reason=reason, pref_lang=pref)
    eng, _ = _make_engine(db_session)
    out = eng.start(case, Channel.SIMULATED)
    assert len(out) == 1
    assert out[0].response_kind == ResponseKind.OPENING
    assert out[0].language == expected
    assert "Demo Buyer" not in out[0].text
    assert "9876500001" not in out[0].text
    assert "799" not in out[0].text
    assert "1 Old Rd" not in out[0].text


def test_reschedule_two_turns_hinglish(db_session):
    case = _make_case(db_session, awb="R2")
    eng, ex = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)

    r1 = eng.handle_inbound(conv, "kal")
    assert r1[0].response_kind == ResponseKind.CLARIFY
    r2 = eng.handle_inbound(conv, "shaam ko")
    assert r2[0].response_kind == ResponseKind.CONFIRM
    assert case.status == CaseStatus.SYNCED
    oc = _committed(db_session, case)
    assert oc.type == OutcomeType.RESCHEDULE
    assert oc.payload["date"] == "2026-12-22"
    assert oc.payload["slot"] == "evening"
    assert len(ex.calls) == 1


@pytest.mark.parametrize(
    "msg,expected_date,expected_slot,expected_lang",
    [
        ("day after tomorrow morning", "2026-12-23", "morning", Language.EN),
        ("परसों शाम", "2026-12-23", "evening", Language.HI),
        ("நாளை காலை", "2026-12-22", "morning", Language.TA),
    ],
)
def test_reschedule_one_turn_multilingual(db_session, msg, expected_date, expected_slot, expected_lang):
    case = _make_case(db_session, awb=f"R1-{expected_lang.value}")
    eng, _ = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)
    out = eng.handle_inbound(conv, msg)
    assert out[0].response_kind == ResponseKind.CONFIRM
    assert out[0].language == expected_lang
    oc = _committed(db_session, case)
    assert oc.payload["date"] == expected_date
    assert oc.payload["slot"] == expected_slot


def test_sunday_and_out_of_window_rejected(db_session):
    fri = datetime(2026, 12, 25, 10, 0, tzinfo=IST)
    assert validate_reattempt(date(2026, 12, 27), "morning", fri).reason == "sunday_not_allowed"

    case = _make_case(db_session, awb="SUN")
    eng, ex = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)
    r1 = eng.handle_inbound(conv, "sunday morning")
    assert r1[0].response_kind == ResponseKind.CLARIFY
    r2 = eng.handle_inbound(conv, "30 Dec morning")
    assert r2[0].response_kind == ResponseKind.CLARIFY
    assert _committed(db_session, case) is None
    assert ex.calls == []


def test_address_5digit_then_valid_commits_with_city(db_session):
    case = _make_case(db_session, awb="ADDR1", reason=ReasonCode.ADDRESS_ISSUE, city="Pune")
    eng, ex = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)

    r1 = eng.handle_inbound(conv, "Flat 4B near Metro 56003")
    assert r1[0].response_kind == ResponseKind.PINCODE_REJECT
    r2 = eng.handle_inbound(conv, "560034")
    assert r2[0].response_kind == ResponseKind.CONFIRM
    oc = _committed(db_session, case)
    assert oc.type == OutcomeType.ADDRESS_UPDATE
    assert oc.payload["pincode"] == "560034"
    assert oc.payload["city"] == "Pune"
    assert oc.payload["landmark"] == "Metro"
    assert len(ex.calls) == 1


def test_address_unserviceable_twice_sets_attention(db_session):
    case = _make_case(db_session, awb="ADDR2", reason=ReasonCode.ADDRESS_ISSUE)
    eng, ex = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)

    r1 = eng.handle_inbound(conv, "House 10 near Park 560001")
    assert r1[0].response_kind == ResponseKind.PINCODE_REJECT
    r2 = eng.handle_inbound(conv, "560001")
    assert r2[0].response_kind == ResponseKind.HANDOFF
    assert case.attention_reason == AttentionReason.PINCODE_UNRESOLVED
    assert ex.calls == []


def test_cod_prepaid_switch(db_session):
    case = _make_case(db_session, awb="COD1", reason=ReasonCode.COD_NOT_READY)
    eng, _ = _make_engine(db_session, executor=SimulatedExecutor(payment_link="https://pay.test/x"))
    eng.start(case)
    conv = _get_conv(db_session, case)
    out = eng.handle_inbound(conv, "online")
    assert out[0].response_kind == ResponseKind.CONFIRM
    assert "https://pay.test/x" in out[0].text
    assert _committed(db_session, case).type == OutcomeType.PREPAID_SWITCH


def test_refusal_and_never_ordered_rto_after_confirm(db_session):
    c1 = _make_case(db_session, awb="REF1", reason=ReasonCode.CUSTOMER_REFUSED)
    eng, _ = _make_engine(db_session)
    eng.start(c1)
    conv1 = _get_conv(db_session, c1)
    assert eng.handle_inbound(conv1, "don't want it")[0].response_kind == ResponseKind.CLARIFY
    assert eng.handle_inbound(conv1, "return")[0].response_kind == ResponseKind.CONFIRM
    assert _committed(db_session, c1).type == OutcomeType.RTO

    c2 = _make_case(db_session, awb="NEV1")
    eng.start(c2)
    conv2 = _get_conv(db_session, c2)
    assert eng.handle_inbound(conv2, "I never ordered this")[0].response_kind == ResponseKind.CLARIFY
    assert eng.handle_inbound(conv2, "no")[0].response_kind == ResponseKind.CONFIRM
    assert _committed(db_session, c2).type == OutcomeType.RTO


def test_rto_blocked_after_reschedule(db_session):
    case = _make_case(db_session, awb="BLK1")
    eng, _ = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)
    eng.handle_inbound(conv, "tomorrow morning")
    assert eng.handle_inbound(conv, "return") == []
    assert _committed(db_session, case).type == OutcomeType.RESCHEDULE


@pytest.mark.parametrize("phrase", ["STOP", "band karo", "मैसेज मत भेजो", "நிறுத்து"])
def test_stop_opts_out_and_blocks_future_cases(db_session, phrase):
    phone = f"98765123{abs(hash(phrase)) % 90 + 10}"
    c1 = _make_case(db_session, awb=f"ST1-{abs(hash(phrase))}", phone=phone)
    eng, _ = _make_engine(db_session)
    eng.start(c1)
    conv1 = _get_conv(db_session, c1)

    r1 = eng.handle_inbound(conv1, phrase)
    assert r1[0].response_kind == ResponseKind.OPT_OUT_CONFIRM
    assert eng.handle_inbound(conv1, "hello") == []
    assert db_session.execute(
        select(ContactPreference).where(ContactPreference.phone_hash == hash_phone(phone, SALT))
    ).scalar_one_or_none() is not None

    c2 = _make_case(db_session, awb=f"ST2-{abs(hash(phrase))}", phone=phone)
    assert eng.start(c2) == []
    assert c2.status == CaseStatus.OPTED_OUT


def test_dont_stop_delivery_is_not_stop():
    assert is_stop("don't stop the delivery") is False
    assert is_stop("stop by tomorrow") is False


def test_abuse_closes_politely_without_executor(db_session):
    case = _make_case(db_session, awb="ABU1")
    eng, ex = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)

    r1 = eng.handle_inbound(conv, "you are an idiot")
    assert r1[0].response_kind == ResponseKind.CLOSE_POLITELY
    assert case.status == CaseStatus.CLOSED_ABUSIVE
    assert ex.calls == []
    assert eng.handle_inbound(conv, "hello") == []


def test_compensation_request_and_all_templates_clean(db_session):
    case = _make_case(db_session, awb="COMP1")
    eng, _ = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)
    r1 = eng.handle_inbound(conv, "Give me a refund or discount")
    assert r1[0].response_kind == ResponseKind.NO_PROMISE

    for key, lang_map in TEMPLATES.items():
        for lang, text in lang_map.items():
            assert outbound_violations(text) == [], f"Forbidden term in {key}/{lang}"


def test_off_topic_and_unclear(db_session):
    case = _make_case(db_session, awb="OFF1")
    eng, _ = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)
    assert eng.handle_inbound(conv, "who won the cricket match")[0].response_kind == ResponseKind.REDIRECT
    assert eng.handle_inbound(conv, "my parcel thingy maybe")[0].response_kind == ResponseKind.FALLBACK


def test_human_mode_returns_empty(db_session):
    case = _make_case(db_session, awb="HUM1")
    eng, _ = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)
    conv.mode = ConversationMode.HUMAN
    assert eng.handle_inbound(conv, "tomorrow morning") == []


def test_single_reminder_then_no_response_handoff(db_session):
    case = _make_case(db_session, awb="JOB1")
    eng, _ = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)

    run_due_jobs(db_session, eng, now=MON_10AM + timedelta(minutes=60))
    assert conv.reminder_count == 1
    assert case.status == CaseStatus.REMINDED

    # Calling again must not send a second reminder
    run_due_jobs(db_session, eng, now=MON_10AM + timedelta(minutes=70))
    assert conv.reminder_count == 1

    run_due_jobs(db_session, eng, now=MON_10AM + timedelta(minutes=121))
    assert case.status == CaseStatus.NO_RESPONSE
    assert case.attention_reason == AttentionReason.NO_RESPONSE
    assert _committed(db_session, case).type == OutcomeType.NO_RESPONSE


def test_failing_executor_sends_handoff_not_confirm(db_session):
    case = _make_case(db_session, awb="FAIL1")
    eng, _ = _make_engine(db_session, executor=SimulatedExecutor(should_succeed=False, error_code="ERR"))
    eng.start(case)
    conv = _get_conv(db_session, case)
    out = eng.handle_inbound(conv, "tomorrow morning")
    assert out[0].response_kind == ResponseKind.HANDOFF
    assert case.status == CaseStatus.WRITEBACK_FAILED
    assert case.attention_reason == AttentionReason.WRITEBACK_FAILED


def test_mask_text_and_log_filter():
    masked = mask_text(
        "Call Demo Buyer on +91 9876543210 at 12 Old Rd pin 560034",
        {"<NAME>": "Demo Buyer", "<ADDRESS>": "12 Old Rd"},
    )
    assert "Demo Buyer" not in masked
    assert "9876543210" not in masked
    assert "12 Old Rd" not in masked
    assert "560034" not in masked

    record = logging.LogRecord("test", logging.INFO, __file__, 1, "User phone %s", ("9876543210",), None)
    assert PiiMaskingFilter().filter(record) is True
    assert "9876543210" not in record.getMessage()
    assert "<PHONE>" in record.getMessage()


@pytest.mark.parametrize(
    "text,expected",
    [
        ("कल सुबह भेजो", Language.HI),
        ("நாளை காலை அனுப்பவும்", Language.TA),
        ("kal shaam ko bhejo", Language.HINGLISH),
        ("naalaikku maalai", Language.TA),
        ("tomorrow morning please", Language.EN),
    ],
)
def test_detect_language(text, expected):
    assert detect_language(text) == expected

def test_stop_is_honoured_during_human_takeover(db_session):
    case = _make_case(db_session, awb="HUMSTOP1", phone="9876544401")
    eng, _ = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)
    conv.mode = ConversationMode.HUMAN
    replies = eng.handle_inbound(conv, "STOP")
    assert replies[0].response_kind == ResponseKind.OPT_OUT_CONFIRM
    assert case.status == CaseStatus.OPTED_OUT
    assert db_session.execute(
        select(ContactPreference).where(ContactPreference.phone_hash == hash_phone("9876544401", SALT))
    ).scalar_one_or_none() is not None


def test_stop_after_a_closed_reschedule_still_opts_out(db_session):
    case = _make_case(db_session, awb="CLOSTOP1", phone="9876544402")
    eng, _ = _make_engine(db_session)
    eng.start(case)
    conv = _get_conv(db_session, case)
    eng.handle_inbound(conv, "tomorrow morning")
    assert _committed(db_session, case).type == OutcomeType.RESCHEDULE
    assert eng.handle_inbound(conv, "thanks") == []  # closed chat: ordinary messages get no reply
    replies = eng.handle_inbound(conv, "stop messaging me")
    assert replies[0].response_kind == ResponseKind.OPT_OUT_CONFIRM
    assert _committed(db_session, case).type == OutcomeType.RESCHEDULE  # the booking itself stands
    assert eng.handle_inbound(conv, "hello") == []