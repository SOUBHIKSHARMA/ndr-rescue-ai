"""S9: operations console API - login, metrics, live shipment list, masked case detail, human takeover."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.console import seed_demo_operator
from app.config import Settings, get_settings
from app.db import get_session
from app.main import app
from app.models.conversations import ContactPreference, Conversation, Outcome
from app.models.enums import (
    AttentionReason, CaseStatus, Channel, ConversationMode, DataSource, DecisionSource, JobStatus,
    OutcomeStatus, OutcomeType, ReasonCode, WritebackAction, WritebackStatus,
)
from app.models.ops import Job, Operator, TmsWriteback
from app.models.shipments import NdrCase, Shipment, ShipmentEvent
from app.safety.passwords import hash_password, verify_password
from app.safety.pii import hash_phone, phone_last4
from app.safety.secrets import generate_encryption_key
from app.safety.session_tokens import issue_token, read_token
from app.services.conversation_engine import ConversationEngine
from app.services.executors import SimulatedExecutor
from app.tms.contracts import PincodeResult

TENANT = "console-test-tenant"
SALT = "console-test-salt"
NOW = datetime(2026, 12, 21, 4, 30, tzinfo=timezone.utc)  # Mon 10:00 IST
SETTINGS = Settings(
    app_encryption_key=generate_encryption_key(), phone_hash_salt=SALT, tms_tenant_id=TENANT,
    console_demo_email="ops@test.demo", console_demo_password="test-pass-123",
)
PII = ("Priya Synthetic", "9876522222", "44 Hidden Lane", "560099")


def _case(db_session, awb, *, status=CaseStatus.NEW, data_source=DataSource.TMS, tenant=TENANT, phone=PII[1]):
    ship = Shipment(
        data_source=data_source, tenant_ref=tenant, awb=awb, brand="boAt", payment_mode="COD", cod_amount=999,
        customer_name=PII[0], customer_phone=phone, customer_phone_hash=hash_phone(phone, SALT),
        phone_last4=phone_last4(phone), preferred_language="en", address_line1=PII[2],
        address_city="Bengaluru", address_pincode=PII[3],
    )
    db_session.add(ship)
    db_session.flush()
    case = NdrCase(
        shipment_id=ship.id, data_source=data_source, tenant_ref=tenant, ndr_id=f"NDR-{awb}", attempt_no=1,
        attempted_at=NOW - timedelta(minutes=5), sla_deadline_at=NOW + timedelta(minutes=25),
        reason_code=ReasonCode.CUSTOMER_NOT_REACHABLE, status=status, created_at=NOW - timedelta(minutes=5),
    )
    db_session.add(case)
    db_session.flush()
    return case


def _engine(db_session):
    return ConversationEngine(
        db_session, pincode_checker=lambda p: PincodeResult(pincode=p, valid=True, serviceable=True),
        executor=SimulatedExecutor(), clock=lambda: NOW, settings=Settings(),
    )


def _conversation(db_session, case):
    return db_session.execute(select(Conversation).where(Conversation.ndr_case_id == case.id)).scalar_one()


@pytest.fixture
def client(db_session):
    seed_demo_operator(db_session, SETTINGS)
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        test_client = TestClient(app)
        token = test_client.post(
            "/api/console/auth/login", json={"email": "ops@test.demo", "password": "test-pass-123"}
        ).json()["token"]
        test_client.headers["Authorization"] = f"Bearer {token}"
        yield test_client
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------- auth

def test_password_hash_round_trip_and_rejects_wrong_or_malformed():
    stored = hash_password("s3cret-pass")
    assert "s3cret-pass" not in stored
    assert verify_password("s3cret-pass", stored)
    assert not verify_password("wrong", stored)
    assert not verify_password("s3cret-pass", "not-a-hash")


def test_tokens_expire_and_detect_tampering():
    token = issue_token("op-1", "secret", ttl_seconds=60, now=1000)
    assert read_token(token, "secret", now=1030) == "op-1"
    assert read_token(token, "secret", now=1061) is None
    assert read_token(token, "other-secret", now=1030) is None
    assert read_token(token[:-2] + "xx", "secret", now=1030) is None


def test_login_me_and_protected_endpoints(db_session, client):
    anonymous = TestClient(app)
    assert anonymous.get("/api/console/metrics").status_code == 401
    assert anonymous.get("/api/console/metrics", headers={"Authorization": "Bearer junk.token"}).status_code == 401
    bad = anonymous.post("/api/console/auth/login", json={"email": "ops@test.demo", "password": "nope"})
    assert bad.status_code == 401
    me = client.get("/api/console/auth/me")
    assert me.status_code == 200 and me.json()["email"] == "ops@test.demo"


def test_seed_is_idempotent_and_repairs_the_demo_password(db_session):
    seed_demo_operator(db_session, SETTINGS)
    operator = db_session.execute(select(Operator).where(Operator.email == "ops@test.demo")).scalar_one()
    operator.password_hash = hash_password("someone-changed-it")
    seed_demo_operator(db_session, SETTINGS)
    operators = db_session.execute(select(Operator).where(Operator.email == "ops@test.demo")).scalars().all()
    assert len(operators) == 1 and verify_password("test-pass-123", operators[0].password_hash)


# ---------------------------------------------------------------- metrics

def _commit(db_session, case, outcome_type, payload, action=None, wb_status=WritebackStatus.SUCCEEDED, minutes=10):
    outcome = Outcome(ndr_case_id=case.id, type=outcome_type, payload=payload, source=DecisionSource.SYSTEM,
                      status=OutcomeStatus.COMMITTED)
    db_session.add(outcome)
    db_session.flush()
    case.first_contact_at = NOW
    case.resolved_at = NOW + timedelta(minutes=minutes)
    if action is not None:
        db_session.add(TmsWriteback(
            ndr_case_id=case.id, outcome_id=outcome.id, data_source=DataSource.TMS, action=action,
            idempotency_key=f"ndr:{case.ndr_id}:{action.value}:test", request_payload=payload, status=wb_status,
        ))
    db_session.flush()


def test_metrics_follow_the_documented_definitions(db_session, client):
    rescued = _case(db_session, "CON-M1", status=CaseStatus.SYNCED)
    _commit(db_session, rescued, OutcomeType.RESCHEDULE, {"date": "2026-12-22", "slot": "evening"},
            WritebackAction.REATTEMPT, minutes=10)
    rto = _case(db_session, "CON-M2", status=CaseStatus.SYNCED)
    _commit(db_session, rto, OutcomeType.RTO, {"reason": "customer_refused"}, WritebackAction.RTO, minutes=30)
    waiting = _case(db_session, "CON-M3", status=CaseStatus.NO_RESPONSE)
    _commit(db_session, waiting, OutcomeType.NO_RESPONSE, {}, minutes=600)  # a hand-off, not a resolution
    waiting.first_contact_at = NOW + timedelta(minutes=40)  # contacted, but after the 30-minute SLA
    waiting.attention_reason = AttentionReason.NO_RESPONSE
    _case(db_session, "CON-M4")  # not contacted yet
    late = _case(db_session, "CON-M5")  # historical attempt, but we only received it now
    late.attempted_at = NOW - timedelta(days=3)
    late.sla_deadline_at = late.attempted_at + timedelta(minutes=30)
    late.created_at = NOW
    late.first_contact_at = NOW + timedelta(minutes=10)
    _case(db_session, "OTHER-1", tenant="someone-else")  # outside the "ours" scope
    db_session.flush()

    body = client.get("/api/console/metrics", params={"scope": "ours"}).json()
    assert body["total_cases"] == 5
    assert body["contacted"] == 4 and body["contacted_pct"] == 80.0
    # within 30 min of reaching us: M1, M2 and M5 (M3 was late); from the attempt itself only M1 and M2
    assert body["contacted_within_sla"] == 3 and body["sla_pct"] == 75.0
    assert body["sla_from_attempt_pct"] == 50.0
    assert body["resolved"] == 2 and body["rescued"] == 1 and body["rescued_pct"] == 25.0
    assert body["avg_resolution_minutes"] == 20.0  # the no-reply hand-off is not averaged in
    assert body["needs_attention"] == 1
    assert body["by_outcome"] == {"RESCHEDULE": 1, "RTO": 1, "NO_RESPONSE": 1}


# ---------------------------------------------------------------- list and detail

def test_shipment_list_filters_and_never_shows_pii(db_session, client):
    contacted = _case(db_session, "CON-L1")
    _engine(db_session).start(contacted, Channel.SIMULATED)
    flagged = _case(db_session, "CON-L2", status=CaseStatus.ESCALATED, phone="9876533333")
    flagged.attention_reason = AttentionReason.ESCALATED_HUMAN
    _case(db_session, "CON-L3", data_source=DataSource.DEMO)  # demo data never appears in the console
    db_session.flush()

    page = client.get("/api/console/shipments", params={"scope": "ours", "per_page": 100})
    assert page.status_code == 200
    awbs = {row["awb"] for row in page.json()["items"]}
    assert {"CON-L1", "CON-L2"} <= awbs and "CON-L3" not in awbs
    for value in PII:
        assert value not in page.text
    row = next(r for r in page.json()["items"] if r["awb"] == "CON-L1")
    assert row["phone_masked"] == "••••••2222" and row["mode"] == "AI" and row["status"] == "CONTACTED"

    only_attention = client.get("/api/console/shipments", params={"scope": "ours", "attention": "true"}).json()
    assert [r["awb"] for r in only_attention["items"]] == ["CON-L2"]
    by_search = client.get("/api/console/shipments", params={"q": "con-l1"}).json()
    assert [r["awb"] for r in by_search["items"]] == ["CON-L1"]
    by_status = client.get("/api/console/shipments", params={"scope": "ours", "status": "ESCALATED"}).json()
    assert by_status["total"] == 1
    assert client.get("/api/console/shipments", params={"status": "BOGUS"}).status_code == 422


def test_case_detail_masks_customer_messages_and_outcome_details(db_session, client):
    case = _case(db_session, "CON-D1")
    engine = _engine(db_session)
    engine.start(case, Channel.SIMULATED)
    conv = _conversation(db_session, case)
    engine.handle_inbound(conv, f"call me on {PII[1]}, I am {PII[0]}")
    engine.handle_inbound(conv, "tomorrow evening")
    db_session.flush()

    response = client.get(f"/api/console/cases/{case.id}")
    assert response.status_code == 200
    for value in PII:
        assert value not in response.text
    body = response.json()
    assert body["customer_name_masked"] == "P•••" and body["pincode_masked"] == "56••••"
    assert body["outcome_type"] == "RESCHEDULE" and set(body["outcome_details"]) <= {"date", "slot"}
    senders = [m["sender"] for m in body["conversation"]["messages"]]
    assert senders[0] == "AI" and "CUSTOMER" in senders
    assert any(e["type"] == "OUTCOME_COMMITTED" for e in body["timeline"])
    assert client.get("/api/console/cases/not-a-uuid").status_code == 404


def test_demo_cases_are_not_reachable(db_session, client):
    demo = _case(db_session, "CON-X1", data_source=DataSource.DEMO)
    assert client.get(f"/api/console/cases/{demo.id}").status_code == 404


# ---------------------------------------------------------------- takeover

def test_takeover_message_guard_and_release(db_session, client):
    case = _case(db_session, "CON-T1")
    _engine(db_session).start(case, Channel.SIMULATED)
    case.attention_reason = AttentionReason.ESCALATED_HUMAN
    conv = _conversation(db_session, case)
    db_session.flush()

    blocked = client.post(f"/api/console/cases/{case.id}/messages", json={"text": "Hello"})
    assert blocked.status_code == 409  # must take over first

    taken = client.post(f"/api/console/cases/{case.id}/takeover")
    assert taken.status_code == 200
    body = taken.json()
    assert body["conversation"]["mode"] == "HUMAN" and body["conversation"]["assigned_operator"] == "Demo NDR Desk"
    assert body["attention_reason"] is None
    reminder = db_session.execute(select(Job).where(Job.dedupe_key == f"reminder:{conv.id}")).scalar_one()
    assert reminder.status == JobStatus.CANCELLED

    refused = client.post(f"/api/console/cases/{case.id}/messages", json={"text": "We will give you a refund"})
    assert refused.status_code == 422

    sent = client.post(f"/api/console/cases/{case.id}/messages",
                       json={"text": f"Hi, this is the delivery desk. Is {PII[1]} still your number?"})
    assert sent.status_code == 200
    last = sent.json()["conversation"]["messages"][-1]
    assert last["sender"] == "OPERATOR" and PII[1] not in last["text"]

    released = client.post(f"/api/console/cases/{case.id}/release").json()
    assert released["conversation"]["mode"] == "AI" and released["conversation"]["assigned_operator"] is None
    events = [e.type for e in db_session.execute(
        select(ShipmentEvent).where(ShipmentEvent.ndr_case_id == case.id)).scalars()]
    assert "OPERATOR_TAKEOVER" in events and "OPERATOR_RELEASE" in events


def test_operator_can_never_message_after_stop(db_session, client):
    case = _case(db_session, "CON-S1", phone="9876544444")
    _engine(db_session).start(case, Channel.SIMULATED)
    client.post(f"/api/console/cases/{case.id}/takeover")
    db_session.add(ContactPreference(phone_hash=hash_phone("9876544444", SALT), opted_out_at=NOW,
                                     keyword_matched="stop"))
    db_session.flush()
    response = client.post(f"/api/console/cases/{case.id}/messages", json={"text": "Just checking in"})
    assert response.status_code == 409 and "STOP" in response.json()["detail"]


def test_takeover_needs_a_conversation(db_session, client):
    case = _case(db_session, "CON-N1")
    assert client.post(f"/api/console/cases/{case.id}/takeover").status_code == 409


def test_console_responses_are_json_serialisable_without_secrets(db_session, client):
    body = client.get("/api/console/metrics").json()
    text = json.dumps(body)
    assert SETTINGS.app_encryption_key not in text and "password" not in text.lower()
    assert ConversationMode.HUMAN.value == "HUMAN"