"""S8: official eval API - exact contract, encrypted keys, synchronous write-backs. Fake TMS, rollback DB, no network."""
import json
import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.eval import get_client_factory
from app.config import Settings, get_settings
from app.db import get_session
from app.main import app
from app.models.conversations import Conversation
from app.models.credentials import TenantCredential
from app.models.enums import Channel, DataSource, WritebackStatus
from app.models.ops import TmsWriteback
from app.models.shipments import Shipment
from app.safety.secrets import decrypt_secret, generate_encryption_key, tenant_ref_for_key
from app.tms.client import TmsClient
from app.tms.rate_limiter import RateLimiter

ENC_KEY = generate_encryption_key()
TMS_KEY = "dummy-eval-key"  # gitleaks:allow
AWB = "EVALAWB000001"


def _ndr_record(awb: str, reason: str = "CUSTOMER_NOT_REACHABLE", lang: str | None = "en") -> dict:
    return {
        "ndr_id": f"NDR-{awb}", "awb": awb, "brand": "boAt", "reason_code": reason,
        "courier_remark": "Customer not reachable", "attempt_no": 1,
        "attempted_at": "2026-12-25T09:30:00.000Z", "payment_mode": "COD", "cod_amount": 999,
        "customer": {"name": "Synthetic Buyer", "phone": "9876511111", "preferred_language": lang},
        "address": {"line1": "12 Test Street", "city": "Bengaluru", "pincode": "560034"},
        "items": [{"sku": "SKU1", "name": "Earbuds", "qty": 1}],
    }


class FakeTms:
    def __init__(self, reason: str = "CUSTOMER_NOT_REACHABLE") -> None:
        self.reason = reason
        self.requests: list[tuple[str, str, dict, str | None, str | None]] = []
        self.applied: dict[str, dict] = {}
        self.state = {"status": "DELIVERY_FAILED", "next_attempt": None, "payment_mode": "COD",
                      "payment_link": None, "opted_out": False,
                      "address": {"line1": "12 Test Street", "city": "Bengaluru", "pincode": "560034"}}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        key = request.headers.get("Idempotency-Key")
        self.requests.append((request.method, path, body, key, request.headers.get("Authorization")))
        if request.method == "GET" and path == "/v1/ndr":
            awb = request.url.params.get("awb")
            data = [_ndr_record(awb, self.reason)] if awb and awb.startswith("EVAL") else []
            return httpx.Response(200, json={"data": data, "per_page": 50, "total": len(data), "next_page": None})
        if request.method == "GET" and path.startswith("/v1/pincodes/"):
            pin = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"pincode": pin, "valid": len(pin) == 6, "serviceable": pin != "560001"})
        awb = path.split("/")[3]
        if request.method == "GET":
            return httpx.Response(200, json={"awb": awb, **self.state})
        if key not in self.applied:
            if path.endswith("/reattempt"):
                self.state["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            elif path.endswith("/opt-out"):
                self.state["opted_out"] = True
            elif path.endswith("/payment-mode"):
                self.state["payment_mode"] = "PREPAID"
                self.state["payment_link"] = "https://pay.example.test/xyz"
            self.applied[key] = {"awb": awb, **self.state}
        return httpx.Response(200, json=self.applied[key])

    def posts(self):
        return [r for r in self.requests if r[0] == "POST"]


@pytest.fixture
def api(db_session):
    """TestClient with the eval API enabled, the rollback DB session and a fake TMS."""
    fake = FakeTms()
    settings = Settings(eval_api_enabled=True, app_encryption_key=ENC_KEY, phone_hash_salt="eval-test-salt")

    def client_factory(api_key, tenant_ref, calls):
        limiter = RateLimiter(max_calls=1000, period_seconds=60, clock=lambda: 0.0, sleep=lambda _: None)
        return TmsClient("https://tms.example.test", api_key, tenant_ref, limiter, sleep=lambda _: None,
                         transport=httpx.MockTransport(fake.handler), rng=random.Random(1), on_call=calls.append)

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_client_factory] = lambda: client_factory
    try:
        yield TestClient(app), fake
    finally:
        app.dependency_overrides.clear()


def _create(client, awb=AWB, key=TMS_KEY):
    return client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})


def test_eval_api_is_off_unless_enabled(db_session):
    app.dependency_overrides[get_settings] = lambda: Settings(eval_api_enabled=False)
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        client = TestClient(app)
        assert _create(client).status_code == 404
        assert client.post("/api/eval/conversations/abc/messages", json={"text": "hi"}).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_create_returns_exact_contract_and_reason_specific_opening(api, db_session):
    client, fake = api
    response = _create(client)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"conversation_id", "messages"}
    assert len(body["messages"]) == 1 and set(body["messages"][0]) == {"text"}
    text = body["messages"][0]["text"]
    assert text and "Synthetic Buyer" not in text and "9876511111" not in text and "12 Test Street" not in text
    # NDR fetched with the evaluator's key, by AWB
    method, path, _, _, auth = fake.requests[0]
    assert (method, path, auth) == ("GET", "/v1/ndr", f"Bearer {TMS_KEY}")
    conversation = db_session.get(Conversation, __import__("uuid").UUID(body["conversation_id"]))
    assert conversation.channel == Channel.EVAL_API
    shipment = db_session.execute(select(Shipment).where(Shipment.awb == AWB)).scalar_one()
    assert shipment.data_source == DataSource.TMS and shipment.tenant_ref == tenant_ref_for_key(TMS_KEY)


def test_key_is_stored_encrypted_never_in_plain_text(api, db_session):
    client, _ = api
    _create(client)
    ref = tenant_ref_for_key(TMS_KEY)
    credential = db_session.execute(select(TenantCredential).where(TenantCredential.tenant_ref == ref)).scalar_one()
    assert TMS_KEY not in credential.api_key_encrypted
    assert TMS_KEY not in credential.tenant_ref
    assert decrypt_secret(credential.api_key_encrypted, ENC_KEY) == TMS_KEY


def _valid_day_phrase() -> str:
    """The eval API uses the real clock, so never ask for a Sunday (tests also run on Saturdays)."""
    tomorrow = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
    return "monday evening" if tomorrow.weekday() == 6 else "tomorrow evening"


def test_message_reply_comes_after_the_tms_write(api, db_session):
    client, fake = api
    conversation_id = _create(client).json()["conversation_id"]
    response = client.post(f"/api/eval/conversations/{conversation_id}/messages", json={"text": _valid_day_phrase()})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"messages"} and body["messages"] and set(body["messages"][0]) == {"text"}
    posts = fake.posts()
    assert len(posts) == 1 and posts[0][1] == f"/v1/shipments/{AWB}/reattempt"
    assert posts[0][3]  # Idempotency-Key header sent
    row = db_session.execute(
        select(TmsWriteback).where(TmsWriteback.idempotency_key == posts[0][3])
    ).scalar_one()
    assert row.status == WritebackStatus.SUCCEEDED and row.idempotency_key == posts[0][3]


def test_stop_opts_out_in_tms_and_silences_the_conversation(api):
    client, fake = api
    conversation_id = _create(client).json()["conversation_id"]
    first = client.post(f"/api/eval/conversations/{conversation_id}/messages", json={"text": "STOP"}).json()
    assert len(first["messages"]) == 1
    assert fake.posts()[-1][1] == f"/v1/shipments/{AWB}/opt-out"
    after = client.post(f"/api/eval/conversations/{conversation_id}/messages", json={"text": "hello?"}).json()
    assert after == {"messages": []}


def test_same_awb_twice_returns_the_same_conversation(api):
    client, _ = api
    first = _create(client).json()
    second = _create(client).json()
    assert first["conversation_id"] == second["conversation_id"]
    assert first["messages"] == second["messages"]


def test_unknown_awb_and_unknown_conversation_return_404(api):
    client, _ = api
    assert _create(client, awb="NOPE123").status_code == 404
    assert client.post("/api/eval/conversations/not-a-uuid/messages", json={"text": "hi"}).status_code == 404
    random_id = "00000000-0000-0000-0000-000000000000"
    assert client.post(f"/api/eval/conversations/{random_id}/messages", json={"text": "hi"}).status_code == 404


def test_prepaid_flow_returns_the_payment_link(api):
    client, fake = api
    fake.reason = "COD_NOT_READY"
    conversation_id = _create(client, awb="EVALCOD0001").json()["conversation_id"]
    body = client.post(f"/api/eval/conversations/{conversation_id}/messages",
                       json={"text": "I will pay online"}).json()
    assert any("https://pay.example.test/xyz" in m["text"] for m in body["messages"])
    assert fake.posts()[-1][2] == {"mode": "prepaid"}