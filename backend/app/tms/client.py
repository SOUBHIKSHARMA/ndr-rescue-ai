"""TMS HTTP client: rate-limited, retrying, idempotent, lost-response-safe, and PII/secret-safe."""
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
import random
import re
import time
from typing import Literal
from urllib.parse import quote

import httpx

from app.tms.contracts import ErrorBody, NdrPage, NdrRecord, PincodeResult, ShipmentSummary
from app.tms.rate_limiter import RateLimiter
from app.tms.reconcile import is_applied
from app.tms.retry import RETRYABLE_STATUS, next_delay

VALID_SLOTS = {"morning", "afternoon", "evening"}
_DIGIT_RUN_RE = re.compile(r"\d{5,}")


def _sanitize_message(raw: str | None, fallback: str) -> str:
    text = (raw or fallback).strip()
    text = _DIGIT_RUN_RE.sub("#####", text)
    return text[:200]


class TmsError(Exception):
    """Base error for TMS calls. Never contains API keys, headers, or raw bodies."""

    def __init__(
        self,
        endpoint: str,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.status_code = status_code
        self.error_code = error_code
        self.message = _sanitize_message(message, f"TMS error on {endpoint}")
        super().__init__(self.__str__())

    def __str__(self) -> str:
        parts = [f"{self.endpoint}"]
        if self.status_code is not None:
            parts.append(f"HTTP {self.status_code}")
        if self.error_code:
            parts.append(f"[{self.error_code}]")
        parts.append(self.message)
        return " - ".join(parts)


class TmsAuthError(TmsError):
    """401 / 403 authentication or permission failure."""


class TmsNotFound(TmsError):
    """404 resource not found."""


class TmsConflict(TmsError):
    """409 state conflict (e.g. RTO after reattempt/opt-out)."""


class TmsValidationError(TmsError):
    """400 / 422 / other non-retryable 4xx error."""


class TmsUnavailable(TmsError):
    """Retries exhausted on 429 / 5xx / network error."""


class TmsAmbiguousWrite(TmsError):
    """Write finished with no response (timeout/connection error); caller must reconcile."""


@dataclass(frozen=True)
class CallRecord:
    endpoint_name: str
    method: str
    status_code: int | None
    attempt: int
    latency_ms: int
    rate_limited: bool
    idempotency_key: str | None


@dataclass(frozen=True)
class WriteResult:
    status: Literal["SUCCEEDED", "RECONCILED", "AMBIGUOUS"]
    summary: ShipmentSummary | None = None


class TmsClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        tenant_ref: str,
        limiter: RateLimiter,
        *,
        timeout_seconds: float = 20.0,
        max_read_attempts: int = 4,
        max_write_attempts: int = 3,
        backoff_base: float = 1.0,
        backoff_cap: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        on_call: Callable[[CallRecord], None] | None = None,
        transport: httpx.BaseTransport | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._api_key = api_key
        self._tenant_ref = tenant_ref
        self._limiter = limiter
        self._max_read_attempts = max_read_attempts
        self._max_write_attempts = max_write_attempts
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        self._sleep = sleep
        self._on_call = on_call
        self._rng = rng
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "TmsClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _emit(self, record: CallRecord) -> None:
        if self._on_call is not None:
            self._on_call(record)

    def _parse_error(self, response: httpx.Response) -> tuple[str | None, str]:
        try:
            body = ErrorBody.model_validate(response.json())
            return body.error.code, _sanitize_message(body.error.message, f"HTTP {response.status_code}")
        except Exception:
            return None, f"HTTP {response.status_code}"

    def _raise_for_4xx(self, endpoint_name: str, response: httpx.Response) -> None:
        code, msg = self._parse_error(response)
        status = response.status_code
        kwargs = {"status_code": status, "error_code": code}
        if status in (401, 403):
            raise TmsAuthError(endpoint_name, msg, **kwargs)
        if status == 404:
            raise TmsNotFound(endpoint_name, msg, **kwargs)
        if status == 409:
            raise TmsConflict(endpoint_name, msg, **kwargs)
        raise TmsValidationError(endpoint_name, msg, **kwargs)

    def _request(
        self,
        method: str,
        path: str,
        endpoint_name: str,
        *,
        params: dict[str, object] | None = None,
        json: dict[str, object] | None = None,
        idempotency_key: str | None = None,
        is_write: bool = False,
    ) -> object:
        if is_write and not idempotency_key:
            raise ValueError(f"Write endpoint {endpoint_name} requires a non-empty idempotency_key")

        max_attempts = self._max_write_attempts if is_write else self._max_read_attempts
        last_no_response = False
        last_status: int | None = None

        for attempt in range(1, max_attempts + 1):
            self._limiter.acquire(self._tenant_ref)
            headers = {
                "Authorization": f"Bearer {self._api_key}",
                "Accept": "application/json",
            }
            if is_write and idempotency_key:
                headers["Idempotency-Key"] = idempotency_key

            t0 = time.monotonic()
            try:
                response = self._client.request(method, path, params=params, json=json, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError):
                latency_ms = int((time.monotonic() - t0) * 1000)
                self._emit(CallRecord(endpoint_name, method, None, attempt, latency_ms, False, idempotency_key))
                last_no_response = True
                last_status = None
                if attempt < max_attempts:
                    self._sleep(next_delay(attempt, base=self._backoff_base, cap=self._backoff_cap, rng=self._rng))
                continue

            latency_ms = int((time.monotonic() - t0) * 1000)
            status = response.status_code
            rate_limited = status == 429
            self._emit(CallRecord(endpoint_name, method, status, attempt, latency_ms, rate_limited, idempotency_key))

            if 200 <= status < 300:
                return response.json()

            if status in RETRYABLE_STATUS:
                last_no_response = False
                last_status = status
                retry_after = response.headers.get("Retry-After") if rate_limited else None
                delay = next_delay(
                    attempt,
                    retry_after_header=retry_after,
                    base=self._backoff_base,
                    cap=self._backoff_cap,
                    rng=self._rng,
                )
                if rate_limited:
                    self._limiter.penalize(self._tenant_ref, delay)
                if attempt < max_attempts:
                    self._sleep(delay)
                continue

            self._raise_for_4xx(endpoint_name, response)

        if is_write and last_no_response:
            raise TmsAmbiguousWrite(endpoint_name, "No response received after write retries", status_code=None)
        raise TmsUnavailable(endpoint_name, "TMS unavailable after retries", status_code=last_status)

    # ---------- Reads ----------

    def list_ndrs(self, status: str = "open", page: int = 1, per_page: int = 50) -> NdrPage:
        data = self._request(
            "GET",
            "/v1/ndr",
            "ndr.list",
            params={"status": status, "page": page, "per_page": per_page},
        )
        return NdrPage.model_validate(data)

    def iter_ndrs(self, status: str = "open", per_page: int = 50, max_pages: int = 200) -> Iterator[NdrRecord]:
        page = 1
        for _ in range(max_pages):
            result = self.list_ndrs(status=status, page=page, per_page=per_page)
            yield from result.data
            if result.next_page is None:
                return
            page = result.next_page

    def get_ndr_by_awb(self, awb: str) -> NdrRecord | None:
        data = self._request("GET", "/v1/ndr", "ndr.by_awb", params={"awb": awb})
        page = NdrPage.model_validate(data)
        return page.data[0] if page.data else None

    def get_shipment(self, awb: str) -> ShipmentSummary:
        encoded = quote(awb, safe="")
        data = self._request("GET", f"/v1/shipments/{encoded}", "shipment.get")
        return ShipmentSummary.model_validate(data)

    def check_pincode(self, pincode: str) -> PincodeResult:
        encoded = quote(pincode, safe="")
        data = self._request("GET", f"/v1/pincodes/{encoded}", "pincode.get")
        return PincodeResult.model_validate(data)

    # ---------- Writes ----------

    def reattempt(
        self,
        awb: str,
        *,
        date: date,
        slot: str,
        note: str,
        idempotency_key: str,
    ) -> ShipmentSummary:
        if slot not in VALID_SLOTS:
            raise ValueError(f"Invalid slot {slot!r}; expected one of {sorted(VALID_SLOTS)}")
        encoded = quote(awb, safe="")
        data = self._request(
            "POST",
            f"/v1/shipments/{encoded}/reattempt",
            "shipment.reattempt",
            json={"date": date.isoformat(), "slot": slot, "note": note},
            idempotency_key=idempotency_key,
            is_write=True,
        )
        return ShipmentSummary.model_validate(data)

    def update_address(
        self,
        awb: str,
        *,
        line1: str,
        landmark: str,
        city: str,
        pincode: str,
        idempotency_key: str,
    ) -> ShipmentSummary:
        encoded = quote(awb, safe="")
        data = self._request(
            "POST",
            f"/v1/shipments/{encoded}/address",
            "shipment.address",
            json={"line1": line1, "landmark": landmark, "city": city, "pincode": pincode},
            idempotency_key=idempotency_key,
            is_write=True,
        )
        return ShipmentSummary.model_validate(data)

    def set_prepaid(self, awb: str, *, idempotency_key: str) -> ShipmentSummary:
        encoded = quote(awb, safe="")
        data = self._request(
            "POST",
            f"/v1/shipments/{encoded}/payment-mode",
            "shipment.payment_mode",
            json={"mode": "prepaid"},
            idempotency_key=idempotency_key,
            is_write=True,
        )
        return ShipmentSummary.model_validate(data)

    def rto(self, awb: str, *, reason: str, idempotency_key: str) -> ShipmentSummary:
        encoded = quote(awb, safe="")
        data = self._request(
            "POST",
            f"/v1/shipments/{encoded}/rto",
            "shipment.rto",
            json={"reason": reason},
            idempotency_key=idempotency_key,
            is_write=True,
        )
        return ShipmentSummary.model_validate(data)

    def opt_out(self, awb: str, *, idempotency_key: str) -> ShipmentSummary:
        encoded = quote(awb, safe="")
        data = self._request(
            "POST",
            f"/v1/shipments/{encoded}/opt-out",
            "shipment.opt_out",
            json={},
            idempotency_key=idempotency_key,
            is_write=True,
        )
        return ShipmentSummary.model_validate(data)

    def perform_write(
        self,
        action: str,
        awb: str,
        payload: dict,
        idempotency_key: str,
    ) -> WriteResult:
        """Execute a TMS write with automatic lost-response reconciliation."""
        act = action.strip().upper()
        try:
            if act == "REATTEMPT":
                raw_date = payload["date"]
                d = raw_date if isinstance(raw_date, date) else date.fromisoformat(str(raw_date))
                summary = self.reattempt(
                    awb,
                    date=d,
                    slot=str(payload["slot"]),
                    note=str(payload.get("note", "")),
                    idempotency_key=idempotency_key,
                )
            elif act == "ADDRESS":
                summary = self.update_address(
                    awb,
                    line1=str(payload["line1"]),
                    landmark=str(payload["landmark"]),
                    city=str(payload["city"]),
                    pincode=str(payload["pincode"]),
                    idempotency_key=idempotency_key,
                )
            elif act == "PAYMENT_MODE":
                summary = self.set_prepaid(awb, idempotency_key=idempotency_key)
            elif act == "RTO":
                summary = self.rto(awb, reason=str(payload["reason"]), idempotency_key=idempotency_key)
            elif act == "OPT_OUT":
                summary = self.opt_out(awb, idempotency_key=idempotency_key)
            else:
                raise ValueError(f"Unknown write action: {action!r}")
            return WriteResult(status="SUCCEEDED", summary=summary)
        except TmsAmbiguousWrite:
            try:
                summary = self.get_shipment(awb)
            except TmsUnavailable:
                return WriteResult(status="AMBIGUOUS", summary=None)
            if is_applied(act, summary, payload):
                return WriteResult(status="RECONCILED", summary=summary)
            return WriteResult(status="AMBIGUOUS", summary=None)

    # ---------- Sandbox ----------

    def create_sandbox_ndr(
        self,
        *,
        reason_code: str,
        language: str,
        customer_name: str,
        idempotency_key: str,
    ) -> NdrRecord:
        data = self._request(
            "POST",
            "/v1/sandbox/ndr",
            "sandbox.create_ndr",
            json={"reason_code": reason_code, "language": language, "customer_name": customer_name},
            idempotency_key=idempotency_key,
            is_write=True,
        )
        return NdrRecord.model_validate(data)