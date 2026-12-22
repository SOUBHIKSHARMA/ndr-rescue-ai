"""Tests for bonus Indian languages: Bangla (bn), Telugu (te), and Hindi Devanagari detection."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.agent.language import detect_language
from app.agent.templates import TEMPLATES
from app.config import Settings
from app.models.conversations import Conversation, Outcome
from app.models.enums import CaseStatus, DataSource, Language, OutcomeStatus, OutcomeType, ReasonCode, ResponseKind
from app.models.shipments import NdrCase, Shipment
from app.safety.guard import outbound_violations
from app.safety.optout import is_stop
from app.safety.pii import hash_phone
from app.services.conversation_engine import ConversationEngine
from app.services.executors import SimulatedExecutor
from app.tms.contracts import PincodeResult

IST = ZoneInfo("Asia/Kolkata")
MON_10AM = datetime(2026, 12, 21, 10, 0, tzinfo=IST)


def _make_case(db_session, awb: str, pref_lang: str, phone: str) -> NdrCase:
    ship = Shipment(
        data_source=DataSource.DEMO,
        tenant_ref="demo-tenant",
        awb=awb,
        brand="TestBrand",
        payment_mode="COD",
        cod_amount=599,
        customer_name="Demo User",
        customer_phone=phone,
        customer_phone_hash=hash_phone(phone, "salt"),
        preferred_language=pref_lang,
        address_line1="10 Sample Rd",
        address_city="Kolkata",
        address_pincode="700001",
    )
    db_session.add(ship)
    db_session.flush()
    case = NdrCase(
        shipment_id=ship.id,
        data_source=DataSource.DEMO,
        tenant_ref="demo-tenant",
        ndr_id=f"NDR-{awb}",
        attempt_no=1,
        attempted_at=MON_10AM - timedelta(minutes=5),
        reason_code=ReasonCode.CUSTOMER_NOT_REACHABLE,
        status=CaseStatus.NEW,
    )
    db_session.add(case)
    db_session.flush()
    return case


def _make_engine(db_session) -> ConversationEngine:
    return ConversationEngine(
        db_session,
        pincode_checker=lambda p: PincodeResult(pincode=p, valid=True, serviceable=True),
        executor=SimulatedExecutor(),
        clock=lambda: MON_10AM,
        settings=Settings(reminder_delay_minutes=60, handoff_delay_minutes=60),
    )


@pytest.mark.parametrize(
    "text,expected",
    [
        ("কাল সকাল পাঠাও", Language.BN),
        ("kaal sokaal pathao", Language.BN),
        ("రేపు ఉదయం పంపండి", Language.TE),
        ("repu morning pampandi", Language.TE),
    ],
)
def test_detect_bn_te(text, expected):
    assert detect_language(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "परसों शाम को भेज दो",
        "मैंने ऑर्डर नहीं किया",
        "बंद करो",
        "कल सुबह डिलीवरी कर दो",
        "कृपया मेरा पता अपडेट कर दो",
    ],
)
def test_all_devanagari_detected_as_hindi(text):
    assert detect_language(text) == Language.HI


@pytest.mark.parametrize(
    "pref,msg,expected_lang,expected_date,expected_slot",
    [
        ("bn", "কাল সকাল", Language.BN, "2026-12-22", "morning"),
        ("te", "రేపు మధ్యాహ్నం", Language.TE, "2026-12-22", "afternoon"),
    ],
)
def test_opening_and_one_turn_reschedule_bn_te(db_session, pref, msg, expected_lang, expected_date, expected_slot):
    case = _make_case(db_session, f"BONUS-{pref}", pref, f"987654110{len(pref)}")
    eng = _make_engine(db_session)
    opening = eng.start(case)
    assert opening[0].language == expected_lang
    assert opening[0].response_kind == ResponseKind.OPENING

    conv = db_session.execute(select(Conversation).where(Conversation.ndr_case_id == case.id)).scalar_one()
    reply = eng.handle_inbound(conv, msg)
    assert reply[0].response_kind == ResponseKind.CONFIRM
    assert reply[0].language == expected_lang

    oc = db_session.execute(
        select(Outcome).where(Outcome.ndr_case_id == case.id, Outcome.status == OutcomeStatus.COMMITTED)
    ).scalar_one()
    assert oc.type == OutcomeType.RESCHEDULE
    assert oc.payload["date"] == expected_date
    assert oc.payload["slot"] == expected_slot


@pytest.mark.parametrize("phrase", ["বন্ধ করো", "মেসেজ পাঠাবেন না", "ఆపండి", "మెసేజ్ పంపకండి"])
def test_stop_bn_te(phrase):
    assert is_stop(phrase) is True


def test_all_six_languages_have_every_template_clean():
    all_langs = set(Language)
    assert len(all_langs) == 6
    for key, lang_map in TEMPLATES.items():
        assert set(lang_map.keys()) == all_langs, f"Language mismatch in template {key}"
        for lang, text in lang_map.items():
            assert outbound_violations(text) == [], f"Forbidden term in {key}/{lang}"