"""S6: real TMS write-backs through the outbox. Fake TMS via httpx.MockTransport; rollback DB fixture; no network."""
import json
import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select

from app.config import Settings
from app.models.conversations import ContactPreference, Conversation, Outcome
from app.models.enums import (
    CaseStatus, DataSource, DecisionSource, JobStatus, OutcomeStatus, OutcomeType, ReasonCode,
    ResponseKind, WritebackAction, WritebackStatus,
)
from app.models.ops import Job, TmsCall, TmsWriteback
from app.models.shipments import NdrCase, Shipment, ShipmentEvent
from app.safety.pii import hash_phone
from app.services.conversation_engine import ConversationEngine
from app.services.executors import SimulatedExecutor
from app.services.initiation import initiate_new_cases
from app.services.jobs import run_due_jobs
from app.services.tms_executor import REATTEMPT_NOTE, TmsExecutor
from app.tms.client import CallRecord, TmsClient
from app.tms.contracts import PincodeResult
from app.tms.rate_limiter import RateLimiter

IST = ZoneInfo("Asia/Kolkata")
MON_10AM = datetime(2026, 12, 21, 10, 0, tzinfo=IST)
SALT = "executor-test-salt"
TENANT = "tenant-test"


class FakeTms:
    """In-memory TMS that behaves like the verified sandbox contract and records every request."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict, str | None]] = []
        self.applied: dict[str, dict] = {}  # idempotency key -> response (dedupe like the real TMS)
        self.state = {"status": "DELIVERY_FAILED", "next_attempt": None, "payment_mode": "COD",
                      "payment_link": None, "opted_out": False,
                      "address": {"line1": "1 Old Rd", "city": "Bengaluru", "pincode": "560034"}}
        self.fail_posts_with: int | None = None   # e.g. 422 / 409
        self.timeout_posts = False                # simulate lost responses
        self.apply_before_timeout = False         # write applied, but the response is lost
        self.on_post = None                       # optional hook(request) for assertions

    def summary(self, awb: str) -> dict:
        return {"awb": awb, **self.state}

    def _apply(self, path: str, body: dict) -> None:
        if path.endswith("/reattempt"):
            self.state["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            self.state["status"] = "REATTEMPT_SCHEDULED"
        elif path.endswith("/address"):
            self.state["address"] = {"line1": body["line1"], "city": body["city"], "pincode": body["pincode"]}
        elif path.endswith("/payment-mode"):
            self.state["payment_mode"] = "PREPAID"
            self.state["payment_link"] = "https://pay.example.test/abc"
        elif path.endswith("/rto"):
            self.state["status"] = "RTO_CONFIRMED"
        elif path.endswith("/opt-out"):
            self.state["opted_out"] = True

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        awb = path.split("/")[3] if path.startswith("/v1/shipments/") else ""
        body = json.loads(request.content) if request.content else {}
        key = request.headers.get("Idempotency-Key")
        self.requests.append((request.method, path, body, key))
        if request.method == "GET":
            return httpx.Response(200, json=self.summary(awb))
        if self.on_post:
            self.on_post(request)
        if self.fail_posts_with:
            return httpx.Response(self.fail_posts_with,
                                  json={"error": {"code": "pincode_not_serviceable", "message": "Pincode 560001 not served"}})
        if self.timeout_posts:
            if self.apply_before_timeout and key not in self.applied:
                self._apply(path, body)
                self.applied[key] = self.summary(awb)
            raise httpx.ReadTimeout("simulated lost response")
        if key not in self.applied:
            self._apply(path, body)
            self.applied[key] = self.summary(awb)
        return httpx.Response(200, json=self.applied[key])

    def posts(self) -> list[tuple[str, str, dict, str | None]]:
        return [r for r in self.requests if r[0] == "POST"]


def _client(fake: FakeTms, calls: list[CallRecord] | None = None) -> TmsClient:
    limiter = RateLimiter(max_calls=1000, period_seconds=60, clock=lambda: 0.0, sleep=lambda _: None)
    return TmsClient("https://tms.example.test", "secret-key", TENANT, limiter, max_write_attempts=3,
                     sleep=lambda _: None, transport=httpx.MockTransport(fake.handler), rng=random.Random(1),
                     on_call=calls.append if calls is not None else None)


def _case(db_session, *, source=DataSource.TMS, awb="AWB-T1", phone="9876500011",
          reason=ReasonCode.CUSTOMER_NOT_REACHABLE) -> NdrCase:
    ship = Shipment(data_source=source, tenant_ref=TENANT, awb=awb, brand="TestBrand", payment_mode="COD",
                    customer_name="Test Buyer", customer_phone=phone, customer_phone_hash=hash_phone(phone, SALT),
                    preferred_language="en", address_line1="1 Old Rd", address_city="Bengaluru",
                    address_pincode="560034")
    db_session.add(ship)
    db_session.flush()
    case = NdrCase(shipment_id=ship.id, data_source=source, tenant_ref=TENANT, ndr_id=f"NDR-{awb}", attempt_no=1,
                   attempted_at=MON_10AM - timedelta(minutes=10), reason_code=reason, status=CaseStatus.NEW)
    db_session.add(case)
    db_session.flush()
    return case


def _commit(db_session, case: NdrCase, otype: OutcomeType, payload: dict) -> Outcome:
    outcome = Outcome(ndr_case_id=case.id, type=otype, payload=payload, source=DecisionSource.SYSTEM,
                      status=OutcomeStatus.COMMITTED)
    db_session.add(outcome)
    db_session.flush()
    return outcome


def _executor(db_session, fake: FakeTms, calls=None, now=MON_10AM) -> TmsExecutor:
    return TmsExecutor(db_session, _client(fake, calls), clock=lambda: now, call_buffer=calls, durable=False)


def _row(db_session, case, action) -> TmsWriteback:
    return db_session.execute(
        select(TmsWriteback).where(TmsWriteback.ndr_case_id == case.id, TmsWriteback.action == action)
    ).scalar_one()


def _events(db_session, case) -> list[str]:
    return list(db_session.execute(
        select(ShipmentEvent.type).where(ShipmentEvent.ndr_case_id == case.id).order_by(ShipmentEvent.occurred_at)
    ).scalars())


# ---------------------------------------------------------------- happy path

def test_reattempt_saves_outbox_first_writes_once_and_mirrors_summary(db_session):
    fake = FakeTms()
    case = _case(db_session)
    _commit(db_session, case, OutcomeType.RESCHEDULE, {"date": "2026-12-22", "slot": "evening"})
    seen_in_flight = []
    fake.on_post = lambda req: seen_in_flight.append(
        db_session.execute(select(TmsWriteback.status).where(TmsWriteback.ndr_case_id == case.id)).scalar_one())

    result = _executor(db_session, fake).execute(case, WritebackAction.REATTEMPT, {"date": "2026-12-22", "slot": "evening"})

    assert result.succeeded
    assert seen_in_flight == [WritebackStatus.IN_FLIGHT]  # outbox row existed BEFORE the TMS call
    posts = fake.posts()
    assert len(posts) == 1
    method, path, body, key = posts[0]
    assert path == "/v1/shipments/AWB-T1/reattempt"
    assert body == {"date": "2026-12-22", "slot": "evening", "note": REATTEMPT_NOTE}
    row = _row(db_session, case, WritebackAction.REATTEMPT)
    assert key == row.idempotency_key and row.status == WritebackStatus.SUCCEEDED
    assert row.response_summary["result"] == "SUCCEEDED"
    shipment = db_session.get(Shipment, case.shipment_id)
    assert shipment.next_attempt_slot == "evening" and str(shipment.next_attempt_date) == "2026-12-22"
    assert "WRITEBACK_SUCCEEDED" in _events(db_session, case)


def test_same_action_twice_never_writes_twice(db_session):
    fake = FakeTms()
    case = _case(db_session)
    _commit(db_session, case, OutcomeType.RESCHEDULE, {"date": "2026-12-22", "slot": "morning"})
    executor = _executor(db_session, fake)
    executor.execute(case, WritebackAction.REATTEMPT, {"date": "2026-12-22", "slot": "morning"})
    again = executor.execute(case, WritebackAction.REATTEMPT, {"date": "2026-12-22", "slot": "morning"})
    assert again.succeeded
    assert len(fake.posts()) == 1


def test_prepaid_returns_the_tms_payment_link(db_session):
    fake = FakeTms()
    case = _case(db_session, reason=ReasonCode.COD_NOT_READY)
    _commit(db_session, case, OutcomeType.PREPAID_SWITCH, {})
    result = _executor(db_session, fake).execute(case, WritebackAction.PAYMENT_MODE, {})
    assert result.succeeded and result.payment_link == "https://pay.example.test/abc"
    assert fake.posts()[0][2] == {"mode": "prepaid"}


def test_demo_data_never_calls_the_tms(db_session):
    fake = FakeTms()
    case = _case(db_session, source=DataSource.DEMO, awb="DEMO-1")
    _commit(db_session, case, OutcomeType.RTO, {"reason": "customer_refused"})
    result = _executor(db_session, fake).execute(case, WritebackAction.RTO, {"reason": "customer_refused"})
    assert result.succeeded
    assert fake.requests == []
    assert _row(db_session, case, WritebackAction.RTO).status == WritebackStatus.SIMULATED


# ---------------------------------------------------------------- failures

def test_definite_4xx_marks_failed_without_retry_and_masks_digits(db_session):
    fake = FakeTms()
    fake.fail_posts_with = 422
    case = _case(db_session, reason=ReasonCode.ADDRESS_ISSUE)
    payload = {"line1": "12 MG Road", "landmark": "near temple", "city": "Bengaluru", "pincode": "560001"}
    _commit(db_session, case, OutcomeType.ADDRESS_UPDATE, payload)
    result = _executor(db_session, fake).execute(case, WritebackAction.ADDRESS, payload)
    assert not result.succeeded and result.error_code == "pincode_not_serviceable"
    row = _row(db_session, case, WritebackAction.ADDRESS)
    assert row.status == WritebackStatus.FAILED and row.last_http_status == 422
    assert "560001" not in (row.last_error or "")
    assert len(fake.posts()) == 1  # no retry on a definite answer


def test_lost_response_is_reconciled_from_the_shipment(db_session):
    fake = FakeTms()
    fake.timeout_posts = True
    fake.apply_before_timeout = True  # the TMS applied the write; only the response was lost
    case = _case(db_session)
    _commit(db_session, case, OutcomeType.RESCHEDULE, {"date": "2026-12-23", "slot": "afternoon"})
    result = _executor(db_session, fake).execute(case, WritebackAction.REATTEMPT, {"date": "2026-12-23", "slot": "afternoon"})
    assert result.succeeded
    row = _row(db_session, case, WritebackAction.REATTEMPT)
    assert row.status == WritebackStatus.SUCCEEDED and row.response_summary["result"] == "RECONCILED"
    keys = {key for _, _, _, key in fake.posts()}
    assert keys == {row.idempotency_key}  # every retry used the SAME key


def test_ambiguous_write_schedules_a_retry_that_reuses_the_key(db_session):
    fake = FakeTms()
    fake.timeout_posts = True  # nothing applied, response lost every time
    case = _case(db_session)
    _commit(db_session, case, OutcomeType.RESCHEDULE, {"date": "2026-12-23", "slot": "morning"})
    executor = _executor(db_session, fake)
    first = executor.execute(case, WritebackAction.REATTEMPT, {"date": "2026-12-23", "slot": "morning"})
    assert not first.succeeded and first.error_code == "AMBIGUOUS"
    row = _row(db_session, case, WritebackAction.REATTEMPT)
    assert row.status == WritebackStatus.RETRY_SCHEDULED
    job = db_session.execute(select(Job).where(Job.dedupe_key == f"writeback:{row.id}")).scalar_one()
    assert job.status == JobStatus.QUEUED

    fake.timeout_posts = False  # the TMS recovers
    engine = ConversationEngine(db_session, pincode_checker=lambda p: PincodeResult(pincode=p, valid=True, serviceable=True),
                                executor=executor, clock=lambda: MON_10AM, settings=Settings())
    run_due_jobs(db_session, engine, now=MON_10AM + timedelta(minutes=5), writeback_retry=executor.retry)

    assert row.status == WritebackStatus.SUCCEEDED
    assert {key for _, _, _, key in fake.posts()} == {row.idempotency_key}
    assert job.status == JobStatus.DONE


def test_opt_out_calls_tms_and_marks_preference_synced(db_session):
    fake = FakeTms()
    case = _case(db_session)
    shipment = db_session.get(Shipment, case.shipment_id)
    db_session.add(ContactPreference(phone_hash=shipment.customer_phone_hash, opted_out_at=MON_10AM, keyword_matched="stop"))
    _commit(db_session, case, OutcomeType.OPTED_OUT, {"keyword": "stop"})
    result = _executor(db_session, fake).execute(case, WritebackAction.OPT_OUT, {})
    assert result.succeeded
    assert fake.posts()[0][1] == "/v1/shipments/AWB-T1/opt-out"
    pref = db_session.execute(select(ContactPreference).where(
        ContactPreference.phone_hash == shipment.customer_phone_hash)).scalar_one()
    assert pref.tms_opt_out_synced is True
    assert shipment.opted_out is True


def test_opt_out_after_a_committed_reschedule_still_reaches_the_tms(db_session):
    fake = FakeTms()
    case = _case(db_session)
    _commit(db_session, case, OutcomeType.RESCHEDULE, {"date": "2026-12-22", "slot": "morning"})
    result = _executor(db_session, fake).execute(case, WritebackAction.OPT_OUT, {})
    assert result.succeeded
    anchor = db_session.get(Outcome, _row(db_session, case, WritebackAction.OPT_OUT).outcome_id)
    assert anchor.type == OutcomeType.OPTED_OUT and anchor.status == OutcomeStatus.PROPOSED


def test_http_calls_are_logged_without_bodies(db_session):
    fake = FakeTms()
    calls: list[CallRecord] = []
    case = _case(db_session)
    _commit(db_session, case, OutcomeType.RTO, {"reason": "customer_refused"})
    _executor(db_session, fake, calls).execute(case, WritebackAction.RTO, {"reason": "customer_refused"})
    rows = db_session.execute(select(TmsCall).where(TmsCall.tenant_ref == TENANT)).scalars().all()
    assert len(rows) == 1 and rows[0].endpoint_name == "shipment.rto" and rows[0].status_code == 200
    assert calls == []  # buffer flushed into the table


# ---------------------------------------------------------------- end to end with the engine

def test_engine_confirms_only_after_the_real_write_succeeds(db_session):
    fake = FakeTms()
    case = _case(db_session)
    executor = _executor(db_session, fake)
    engine = ConversationEngine(db_session, pincode_checker=lambda p: PincodeResult(pincode=p, valid=True, serviceable=True),
                                executor=executor, clock=lambda: MON_10AM, settings=Settings())
    engine.start(case)
    conv = db_session.execute(select(Conversation).where(Conversation.ndr_case_id == case.id)).scalar_one()
    replies = engine.handle_inbound(conv, "tomorrow evening please")
    assert replies[-1].response_kind == ResponseKind.CONFIRM
    assert len(fake.posts()) == 1 and fake.posts()[0][2]["slot"] == "evening"
    assert case.status == CaseStatus.SYNCED


def test_engine_sends_action_failed_when_the_tms_rejects(db_session):
    fake = FakeTms()
    fake.fail_posts_with = 409
    case = _case(db_session, reason=ReasonCode.CUSTOMER_REFUSED)
    executor = _executor(db_session, fake)
    engine = ConversationEngine(db_session, pincode_checker=lambda p: PincodeResult(pincode=p, valid=True, serviceable=True),
                                executor=executor, clock=lambda: MON_10AM, settings=Settings())
    engine.start(case)
    conv = db_session.execute(select(Conversation).where(Conversation.ndr_case_id == case.id)).scalar_one()
    engine.handle_inbound(conv, "I don't want it")
    replies = engine.handle_inbound(conv, "cancel it, I don't want it")
    assert replies[-1].response_kind != ResponseKind.CONFIRM
    assert case.status == CaseStatus.WRITEBACK_FAILED


def test_initiation_starts_new_tms_cases_only(db_session):
    tms_case = _case(db_session, awb="AWB-NEW-1", phone="9876500021")
    demo_case = _case(db_session, source=DataSource.DEMO, awb="DEMO-NEW-1", phone="9876500022")
    engine = ConversationEngine(db_session, pincode_checker=lambda p: PincodeResult(pincode=p, valid=True, serviceable=True),
                                executor=SimulatedExecutor(), clock=lambda: MON_10AM, settings=Settings())
    started = initiate_new_cases(db_session, engine, tenant_ref=TENANT)
    assert started == 1
    assert tms_case.status == CaseStatus.CONTACTED
    assert demo_case.status == CaseStatus.NEW