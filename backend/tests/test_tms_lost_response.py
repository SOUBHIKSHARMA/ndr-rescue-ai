"""Tests for idempotency keys, is_applied(), and lost-response reconciliation."""
import json
import random

import httpx
import pytest

from app.tms.client import TmsClient, TmsValidationError
from app.tms.contracts import ShipmentSummary
from app.tms.idempotency import make_idempotency_key
from app.tms.rate_limiter import RateLimiter
from app.tms.reconcile import is_applied


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _summary(**overrides) -> dict:
    base = {
        "awb": "A1",
        "status": "OPEN",
        "next_attempt": None,
        "address": {"line1": "12 MG Road", "city": "Bengaluru", "pincode": "560034"},
        "payment_mode": "COD",
        "payment_link": None,
        "opted_out": False,
    }
    base.update(overrides)
    return base


def _make_client(handler, *, max_write: int = 3) -> TmsClient:
    clock = FakeClock()
    limiter = RateLimiter(max_calls=25, period_seconds=60, clock=clock.time, sleep=clock.sleep)
    return TmsClient(
        "https://tms.example.test",
        "secret-key",
        "tenant-ref-1",
        limiter,
        max_write_attempts=max_write,
        sleep=lambda _: None,
        transport=httpx.MockTransport(handler),
        rng=random.Random(42),
    )


def test_idempotency_key_is_stable_sensitive_and_bounded():
    p1 = {"date": "2026-12-23", "slot": "morning", "note": "hi"}
    p2 = {"slot": "morning", "note": "hi", "date": "2026-12-23"}
    p3 = {"date": "2026-12-23", "slot": "evening", "note": "hi"}

    k1 = make_idempotency_key("NDR-1", "REATTEMPT", p1)
    k2 = make_idempotency_key("NDR-1", "reattempt", p2)
    k3 = make_idempotency_key("NDR-1", "REATTEMPT", p3)
    long_key = make_idempotency_key("N" * 200, "REATTEMPT", p1)

    assert k1 == k2
    assert k1 != k3
    assert len(k1) <= 128
    assert len(long_key) <= 128


def test_timeout_after_apply_then_retry_200_applies_once():
    seen_keys: dict[str, dict] = {}
    apply_count = 0
    attempt = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal apply_count, attempt
        attempt += 1
        key = req.headers["Idempotency-Key"]
        body = json.loads(req.content)
        if key not in seen_keys:
            apply_count += 1
            seen_keys[key] = _summary(next_attempt={"date": body["date"], "slot": body["slot"]})
        if attempt == 1:
            raise httpx.ReadTimeout("simulated lost response")
        return httpx.Response(200, json=seen_keys[key])

    payload = {"date": "2026-12-23", "slot": "morning", "note": "call first"}
    key = make_idempotency_key("N1", "REATTEMPT", payload)
    with _make_client(handler) as client:
        res = client.perform_write("REATTEMPT", "A1", payload, key)

    assert res.status == "SUCCEEDED"
    assert res.summary is not None
    assert res.summary.next_attempt.slot == "morning"
    assert apply_count == 1
    assert attempt == 2


def test_all_writes_timeout_but_shipment_updated_returns_reconciled():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            raise httpx.ReadTimeout("lost response")
        return httpx.Response(200, json=_summary(next_attempt={"date": "2026-12-23", "slot": "afternoon"}))

    payload = {"date": "2026-12-23", "slot": "afternoon", "note": ""}
    with _make_client(handler, max_write=3) as client:
        res = client.perform_write("REATTEMPT", "A1", payload, "k-recon")

    assert res.status == "RECONCILED"
    assert res.summary is not None
    assert res.summary.next_attempt.slot == "afternoon"


def test_all_writes_timeout_and_shipment_unchanged_returns_ambiguous():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            raise httpx.ReadTimeout("lost response")
        return httpx.Response(200, json=_summary(next_attempt=None))

    payload = {"date": "2026-12-23", "slot": "afternoon", "note": ""}
    with _make_client(handler, max_write=3) as client:
        res = client.perform_write("REATTEMPT", "A1", payload, "k-ambig")

    assert res.status == "AMBIGUOUS"
    assert res.summary is None


@pytest.mark.parametrize(
    "action,payload,applied_overrides,not_applied_overrides",
    [
        (
            "REATTEMPT",
            {"date": "2026-12-23", "slot": "morning"},
            {"next_attempt": {"date": "2026-12-23", "slot": "morning"}},
            {"next_attempt": {"date": "2026-12-24", "slot": "evening"}},
        ),
        (
            "ADDRESS",
            {"line1": "24 Park St", "pincode": "560038"},
            {"address": {"line1": "  24 park st ", "city": "BLR", "pincode": "560038"}},
            {"address": {"line1": "12 MG Road", "city": "BLR", "pincode": "560034"}},
        ),
        (
            "PAYMENT_MODE",
            {"mode": "prepaid"},
            {"payment_mode": "Prepaid"},
            {"payment_mode": "COD"},
        ),
        (
            "RTO",
            {"reason": "refused"},
            {"status": "RTO_CONFIRMED"},
            {"status": "OPEN"},
        ),
        (
            "OPT_OUT",
            {},
            {"opted_out": True},
            {"opted_out": False},
        ),
    ],
)
def test_is_applied_all_five_actions(action, payload, applied_overrides, not_applied_overrides):
    applied = ShipmentSummary.model_validate(_summary(**applied_overrides))
    not_applied = ShipmentSummary.model_validate(_summary(**not_applied_overrides))
    assert is_applied(action, applied, payload) is True
    assert is_applied(action, not_applied, payload) is False


def test_definite_422_propagates_without_reconciliation():
    get_called = False

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal get_called
        if req.method == "GET":
            get_called = True
        return httpx.Response(422, json={"error": {"code": "UNSERVICEABLE", "message": "bad pin"}})

    payload = {"line1": "12 Rd", "landmark": "Park", "city": "BLR", "pincode": "560001"}
    with _make_client(handler) as client:
        with pytest.raises(TmsValidationError):
            client.perform_write("ADDRESS", "A1", payload, "k-422")

    assert get_called is False