"""MockTransport tests for TmsClient: instant, deterministic, zero network calls."""
from datetime import date
import random

import httpx
import pytest

from app.tms.client import (
    CallRecord,
    TmsClient,
    TmsConflict,
    TmsNotFound,
    TmsUnavailable,
    TmsValidationError,
)
from app.tms.rate_limiter import RateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def _ndr(ndr_id: str, awb: str) -> dict:
    return {
        "ndr_id": ndr_id,
        "awb": awb,
        "brand": "Acme",
        "reason_code": "ADDRESS_ISSUE",
        "courier_remark": "Not found",
        "attempt_no": 1,
        "attempted_at": "2026-12-22T10:00:00+05:30",
        "payment_mode": "COD",
        "cod_amount": 999,
        "customer": {"name": "Test User", "phone": "9876543210", "preferred_language": "en"},
        "address": {"line1": "12 Road", "city": "Bengaluru", "pincode": "560001"},
        "items": [{"sku": "SKU1", "name": "Tee", "qty": 1}],
    }


def _shipment(awb: str, status: str = "OPEN", opted_out: bool = False) -> dict:
    return {
        "awb": awb,
        "status": status,
        "next_attempt": None,
        "address": {"line1": "12 Road", "city": "Bengaluru", "pincode": "560001"},
        "payment_mode": "COD",
        "payment_link": None,
        "opted_out": opted_out,
    }


def _make_client(handler, *, api_key: str = "secret-test-key", max_read: int = 4, max_write: int = 3):
    clock = FakeClock()
    limiter = RateLimiter(max_calls=25, period_seconds=60, clock=clock.time, sleep=clock.sleep)
    records: list[CallRecord] = []
    sleeps: list[float] = []
    client = TmsClient(
        "https://tms.example.test",
        api_key,
        "tenant-ref-1",
        limiter,
        max_read_attempts=max_read,
        max_write_attempts=max_write,
        sleep=sleeps.append,
        on_call=records.append,
        transport=httpx.MockTransport(handler),
        rng=random.Random(42),
    )
    return client, clock, records, sleeps


def test_iter_ndrs_paginates_all_pages():
    pages = {
        1: {"data": [_ndr("n1", "A1")], "per_page": 50, "total": 3, "next_page": 2},
        2: {"data": [_ndr("n2", "A2")], "per_page": 50, "total": 3, "next_page": 3},
        3: {"data": [_ndr("n3", "A3")], "per_page": 50, "total": 3, "next_page": None},
    }
    seen_pages = []

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.params["per_page"] == "50"
        p = int(req.url.params["page"])
        seen_pages.append(p)
        return httpx.Response(200, json=pages[p])

    client, _, _, _ = _make_client(handler)
    with client:
        items = list(client.iter_ndrs())
    assert [r.awb for r in items] == ["A1", "A2", "A3"]
    assert seen_pages == [1, 2, 3]


def test_iter_ndrs_respects_max_pages_guard():
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"data": [_ndr(f"n{calls}", f"A{calls}")], "per_page": 50, "total": 999, "next_page": calls + 1})

    client, _, _, _ = _make_client(handler)
    with client:
        items = list(client.iter_ndrs(max_pages=3))
    assert len(items) == 3
    assert calls == 3


def test_500_then_200_retries_with_backoff():
    n = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal n
        n += 1
        if n == 1:
            return httpx.Response(500, json={"error": {"code": "ERR", "message": "boom"}})
        return httpx.Response(200, json=_shipment("A1"))

    client, _, records, sleeps = _make_client(handler)
    with client:
        res = client.get_shipment("A1")
    assert res.awb == "A1"
    assert [r.status_code for r in records] == [500, 200]
    assert len(sleeps) == 1


def test_429_retry_after_penalizes_limiter():
    n = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal n
        n += 1
        if n == 1:
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": {"code": "RL", "message": "slow"}})
        return httpx.Response(200, json=_shipment("A1"))

    client, clock, records, sleeps = _make_client(handler)
    with client:
        res = client.get_shipment("A1")
    assert res.awb == "A1"
    assert records[0].rate_limited is True
    assert sleeps == [2.0]
    assert any(1.9 <= s <= 2.1 for s in clock.slept)


def test_404_raises_not_found_without_retry():
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "Missing"}})

    client, _, _, _ = _make_client(handler)
    with client:
        with pytest.raises(TmsNotFound) as exc:
            client.get_shipment("MISSING")
    assert calls == 1
    assert exc.value.error_code == "NOT_FOUND"


def test_422_masks_digits_and_does_not_retry():
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(422, json={"error": {"code": "BAD_PIN", "message": "Bad pincode 560001 and phone 9876543210"}})

    client, _, _, _ = _make_client(handler)
    with client:
        with pytest.raises(TmsValidationError) as exc:
            client.update_address("A1", line1="12 Rd", landmark="Park", city="BLR", pincode="560001", idempotency_key="k1")
    assert calls == 1
    assert exc.value.error_code == "BAD_PIN"
    assert "560001" not in str(exc.value)
    assert "9876543210" not in str(exc.value)
    assert "#####" in str(exc.value)


def test_409_on_rto_raises_conflict():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"error": {"code": "CONFLICT", "message": "Cannot RTO"}})

    client, _, _, _ = _make_client(handler)
    with client:
        with pytest.raises(TmsConflict) as exc:
            client.rto("A1", reason="refused", idempotency_key="k-rto")
    assert exc.value.error_code == "CONFLICT"


def test_write_without_idempotency_key_raises_before_http():
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_shipment("A1"))

    client, _, _, _ = _make_client(handler)
    with client:
        with pytest.raises(ValueError):
            client.opt_out("A1", idempotency_key="")
    assert calls == 0


def test_write_retry_reuses_same_idempotency_key():
    keys: list[str | None] = []

    def handler(req: httpx.Request) -> httpx.Response:
        keys.append(req.headers.get("Idempotency-Key"))
        if len(keys) == 1:
            return httpx.Response(500)
        return httpx.Response(200, json=_shipment("A1"))

    client, _, _, _ = _make_client(handler)
    with client:
        res = client.reattempt("A1", date=date(2026, 12, 23), slot="morning", note="retry test", idempotency_key="idem-123")
    assert res.awb == "A1"
    assert keys == ["idem-123", "idem-123"]


def test_auth_header_sent_and_key_never_leaked():
    seen_auth = None
    secret = "super-secret-api-key-xyz"

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal seen_auth
        seen_auth = req.headers.get("Authorization")
        return httpx.Response(401, json={"error": {"code": "UNAUTHORIZED", "message": "Invalid credentials"}})

    client, _, records, _ = _make_client(handler, api_key=secret)
    with client:
        with pytest.raises(Exception) as exc:
            client.get_shipment("A1")
    assert seen_auth == f"Bearer {secret}"
    assert secret not in str(exc.value)
    assert all(secret not in repr(r) for r in records)


def test_check_pincode_checks_both_booleans():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/99999"):
            return httpx.Response(200, json={"pincode": "99999", "valid": False, "serviceable": False})
        if req.url.path.endswith("/560001"):
            return httpx.Response(200, json={"pincode": "560001", "valid": True, "serviceable": False})
        return httpx.Response(200, json={"pincode": "560034", "valid": True, "serviceable": True})

    client, _, _, _ = _make_client(handler)
    with client:
        assert client.check_pincode("99999").ok is False
        assert client.check_pincode("560001").ok is False
        assert client.check_pincode("560034").ok is True


def test_read_exhausted_500_raises_unavailable():
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    client, _, _, _ = _make_client(handler, max_read=4)
    with client:
        with pytest.raises(TmsUnavailable):
            client.get_shipment("A1")
    assert calls == 4


def test_get_ndr_by_awb_returns_none_when_empty():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [], "per_page": 50, "total": 0, "next_page": None})

    client, _, _, _ = _make_client(handler)
    with client:
        assert client.get_ndr_by_awb("NOPE") is None