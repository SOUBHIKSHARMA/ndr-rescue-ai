"""WhatsApp-style customer chat: start a demo delivery, chat as the customer, see operator messages."""
import json
import random
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api import chat as chat_module
from app.api.eval import get_client_factory
from app.config import Settings, get_settings
from app.db import get_session
from app.main import app
from app.models.conversations import Conversation, Message
from app.models.enums import Channel, ConversationMode, MessageDirection, MessageSender, ResponseKind
from app.tms.client import TmsClient
from app.tms.rate_limiter import RateLimiter

TENANT = "chat-test-tenant"
SETTINGS = Settings(tms_api_key="dummy-chat-key", tms_tenant_id=TENANT, phone_hash_salt="chat-salt")  # gitleaks:allow


class FakeSandbox:
    """Just enough TMS: sandbox NDR creation, pincodes and idempotent writes."""

    def __init__(self) -> None:
        self.counter = 0
        self.accepted_languages = {"en", "hi", "hinglish", "ta"}
        self.requests: list[tuple[str, str, dict, str | None]] = []
        self.applied: dict[str, dict] = {}
        self.state = {"status": "DELIVERY_FAILED", "next_attempt": None, "payment_mode": "COD",
                      "payment_link": None, "opted_out": False,
                      "address": {"line1": "1 Test Rd", "city": "Pune", "pincode": "411001"}}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        key = request.headers.get("Idempotency-Key")
        self.requests.append((request.method, path, body, key))
        if request.method == "POST" and path == "/v1/sandbox/ndr":
            if body["language"] not in self.accepted_languages:
                return httpx.Response(422, json={"error": {"code": "invalid", "message": "language"}})
            self.counter += 1
            awb = f"CHATAWB{self.counter:05d}"
            return httpx.Response(201, json={
                "ndr_id": f"NDR-{awb}", "awb": awb, "brand": "Plum", "reason_code": body["reason_code"],
                "courier_remark": "demo", "attempt_no": 1, "attempted_at": "2026-12-27T05:00:00.000Z",
                "payment_mode": "COD", "cod_amount": 799,
                "customer": {"name": body["customer_name"], "phone": "9876500001",
                             "preferred_language": body["language"]},
                "address": {"line1": "1 Test Rd", "city": "Pune", "pincode": "411001"},
                "items": [{"sku": "S1", "name": "Serum", "qty": 1}],
            })
        if request.method == "GET" and path.startswith("/v1/pincodes/"):
            pin = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"pincode": pin, "valid": len(pin) == 6, "serviceable": True})
        awb = path.split("/")[3]
        if request.method == "GET":
            return httpx.Response(200, json={"awb": awb, **self.state})
        if key not in self.applied:
            if path.endswith("/reattempt"):
                self.state["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            self.applied[key] = {"awb": awb, **self.state}
        return httpx.Response(200, json=self.applied[key])

    def writes(self) -> list[tuple[str, str, dict, str | None]]:
        return [r for r in self.requests if r[0] == "POST" and r[1] != "/v1/sandbox/ndr"]


@pytest.fixture
def chat(db_session):
    fake = FakeSandbox()

    def client_factory(api_key, tenant_ref, calls):
        limiter = RateLimiter(max_calls=1000, period_seconds=60, clock=lambda: 0.0, sleep=lambda _: None)
        return TmsClient("https://tms.example.test", api_key, tenant_ref, limiter, sleep=lambda _: None,
                         transport=httpx.MockTransport(fake.handler), rng=random.Random(1), on_call=calls.append)

    chat_module._starts.clear()
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_client_factory] = lambda: client_factory
    try:
        yield TestClient(app), fake
    finally:
        app.dependency_overrides.clear()
        chat_module._starts.clear()


def _valid_day_phrase() -> str:
    tomorrow = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
    return "monday evening" if tomorrow.weekday() == 6 else "tomorrow evening"


def _start(client, reason="CUSTOMER_NOT_REACHABLE", language="en"):
    return client.post("/api/chat/start", json={"reason_code": reason, "language": language})


def test_start_creates_a_sandbox_delivery_and_returns_the_opening(db_session, chat):
    client, fake = chat
    response = _start(client)
    assert response.status_code == 200
    body = response.json()
    assert body["awb"] == "CHATAWB00001" and body["brand"] == "Plum" and body["handled_by"] == "bot"
    assert [m["sender"] for m in body["messages"]] == ["bot"]
    assert "Plum" in body["messages"][0]["text"]
    created = [r for r in fake.requests if r[1] == "/v1/sandbox/ndr"]
    assert created[0][2]["customer_name"] == "Demo Customer" and created[0][3]  # sent with an Idempotency-Key
    conv = db_session.execute(select(Conversation)).scalars().all()
    assert any(c.channel == Channel.SIMULATED for c in conv)


def test_customer_books_a_slot_and_it_is_written_to_the_tms_once(db_session, chat):
    client, fake = chat
    conversation_id = _start(client).json()["conversation_id"]
    reply = client.post(f"/api/chat/{conversation_id}/messages", json={"text": _valid_day_phrase()})
    assert reply.status_code == 200
    body = reply.json()
    assert [m["sender"] for m in body["messages"]] == ["bot", "customer", "bot"]
    assert body["next_attempt_slot"] == "evening" and body["closed"] is True
    reattempts = [w for w in fake.writes() if w[1].endswith("/reattempt")]
    assert len(reattempts) == 1 and reattempts[0][3].startswith("ndr:")


def test_hindi_chat_opens_in_devanagari(chat):
    client, _ = chat
    text = _start(client, language="hi").json()["messages"][0]["text"]
    assert any("\u0900" <= ch <= "\u097f" for ch in text)


def test_hinglish_still_works_if_the_sandbox_rejects_that_language_code(chat):
    client, fake = chat
    fake.accepted_languages = {"en", "hi", "ta"}
    response = _start(client, language="hinglish")
    assert response.status_code == 200
    sent = [r[2]["language"] for r in fake.requests if r[1] == "/v1/sandbox/ndr"]
    assert sent == ["hinglish", "en"]
    english = _start(client, language="en").json()["messages"][0]["text"]
    assert response.json()["messages"][0]["text"] != english  # opened in Hinglish, not English


def test_operator_messages_after_takeover_appear_in_the_customer_chat(db_session, chat):
    client, _ = chat
    conversation_id = _start(client).json()["conversation_id"]
    conv = db_session.get(Conversation, uuid.UUID(conversation_id))
    conv.mode = ConversationMode.HUMAN
    db_session.add(Message(conversation_id=conv.id, direction=MessageDirection.OUTBOUND,
                           sender=MessageSender.OPERATOR, body="Hi, this is the delivery desk.",
                           body_masked="Hi, this is the delivery desk.", response_kind=ResponseKind.OPERATOR))
    db_session.flush()
    state = client.get(f"/api/chat/{conversation_id}").json()
    assert state["handled_by"] == "agent"
    assert state["messages"][-1] == {**state["messages"][-1], "sender": "agent", "text": "Hi, this is the delivery desk."}
    # while a person handles the chat, the bot stays quiet
    after = client.post(f"/api/chat/{conversation_id}/messages", json={"text": "ok thanks"}).json()
    assert [m["sender"] for m in after["messages"]][-1] == "customer"


def test_stop_ends_the_chat(chat):
    client, _ = chat
    conversation_id = _start(client).json()["conversation_id"]
    body = client.post(f"/api/chat/{conversation_id}/messages", json={"text": "STOP"}).json()
    assert body["opted_out"] is True and body["closed"] is True


def test_only_our_own_simulated_chats_are_reachable(db_session, chat):
    client, _ = chat
    conversation_id = _start(client).json()["conversation_id"]
    conv = db_session.get(Conversation, uuid.UUID(conversation_id))
    conv.channel = Channel.EVAL_API  # an evaluator's conversation must never open here
    db_session.flush()
    assert client.get(f"/api/chat/{conversation_id}").status_code == 404
    assert client.get("/api/chat/not-a-uuid").status_code == 404


def test_bad_input_and_the_start_limit(chat, monkeypatch):
    client, _ = chat
    assert _start(client, language="fr").status_code == 422
    assert _start(client, reason="BOGUS").status_code == 422
    monkeypatch.setattr(chat_module, "MAX_STARTS", 2)
    assert _start(client).status_code == 200 and _start(client).status_code == 200
    assert _start(client).status_code == 429


def test_chat_is_off_when_not_configured(db_session):
    app.dependency_overrides[get_settings] = lambda: Settings(tms_api_key=None, tms_tenant_id=None)
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        assert _start(TestClient(app)).status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_a_stop_in_one_demo_chat_does_not_block_the_next_one(chat):
    """The sandbox can reuse a phone number; every demo chat must still start (live bug, 27 Dec)."""
    client, _ = chat
    first = _start(client).json()["conversation_id"]
    assert client.post(f"/api/chat/{first}/messages", json={"text": "STOP"}).json()["opted_out"] is True
    second = _start(client)
    assert second.status_code == 200 and second.json()["messages"][0]["sender"] == "bot"
