"""Real TMS executor (S6): outbox-first, idempotent, lost-response-safe write-backs.

Flow for every committed action:
  1. Save an outbox row in tms_writebacks FIRST, with a stable Idempotency-Key.
  2. Only DataSource.TMS records may write. DEMO / HARNESS rows are marked SIMULATED and never call the TMS.
  3. Call TmsClient.perform_write (retries with the SAME key; reconciles lost responses via GET /v1/shipments/{awb}).
  4. SUCCEEDED / RECONCILED -> mirror the returned shipment summary and report success.
     AMBIGUOUS / TMS unavailable -> schedule a background retry with the SAME key (never a new decision).
     Definite 4xx (validation, conflict, not found, auth) -> FAILED, ops follow up.
"""
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.conversations import ContactPreference, Outcome
from app.models.enums import (
    DataSource, DecisionSource, EventActor, JobStatus, OutcomeStatus, OutcomeType,
    WritebackAction, WritebackStatus,
)
from app.models.ops import Job, TmsCall, TmsWriteback
from app.models.shipments import NdrCase, Shipment
from app.services.executors import ExecutionResult
from app.services.timeline import add_event
from app.tms.client import CallRecord, TmsClient, TmsError, TmsUnavailable
from app.tms.contracts import ShipmentSummary
from app.tms.idempotency import make_idempotency_key

REATTEMPT_NOTE = "Confirmed by customer via NDR Rescue chat"
RETRY_DELAY = timedelta(minutes=2)
MAX_WRITEBACK_ATTEMPTS = 8
WRITEBACK_RETRY_JOB = "WRITEBACK_RETRY"

_OUTCOME_FOR_ACTION = {
    WritebackAction.REATTEMPT: OutcomeType.RESCHEDULE,
    WritebackAction.ADDRESS: OutcomeType.ADDRESS_UPDATE,
    WritebackAction.PAYMENT_MODE: OutcomeType.PREPAID_SWITCH,
    WritebackAction.RTO: OutcomeType.RTO,
    WritebackAction.OPT_OUT: OutcomeType.OPTED_OUT,
}

_DONE_STATUSES = {WritebackStatus.SUCCEEDED, WritebackStatus.SIMULATED}


def tms_payload(action: WritebackAction, payload: dict) -> dict:
    """Exactly the body fields the TMS documents for each write - nothing else is sent."""
    if action == WritebackAction.REATTEMPT:
        return {"date": str(payload["date"]), "slot": str(payload["slot"]), "note": REATTEMPT_NOTE}
    if action == WritebackAction.ADDRESS:
        return {key: str(payload[key]) for key in ("line1", "landmark", "city", "pincode")}
    if action == WritebackAction.PAYMENT_MODE:
        return {"mode": "prepaid"}
    if action == WritebackAction.RTO:
        return {"reason": str(payload.get("reason") or "customer_request")}
    if action == WritebackAction.OPT_OUT:
        return {}
    raise ValueError(f"Unknown write-back action: {action!r}")


def summary_digest(summary: ShipmentSummary) -> dict:
    """Non-PII view of a TMS shipment summary, safe to store in response_summary."""
    return {
        "status": summary.status,
        "payment_mode": summary.payment_mode,
        "opted_out": summary.opted_out,
        "next_attempt": (
            {"date": summary.next_attempt.date.isoformat(), "slot": summary.next_attempt.slot}
            if summary.next_attempt
            else None
        ),
        "has_payment_link": bool(summary.payment_link),
    }


def mirror_summary(shipment: Shipment, summary: ShipmentSummary) -> None:
    """Keep our shipment row in step with what the TMS now says."""
    shipment.tms_status = summary.status
    if summary.payment_mode is not None:
        shipment.payment_mode = summary.payment_mode
    shipment.payment_link = summary.payment_link
    shipment.opted_out = summary.opted_out
    if summary.next_attempt is not None:
        shipment.next_attempt_date = summary.next_attempt.date
        shipment.next_attempt_slot = summary.next_attempt.slot
    if summary.address is not None:
        if summary.address.line1:
            shipment.address_line1 = summary.address.line1
        if summary.address.city:
            shipment.address_city = summary.address.city
        if summary.address.pincode:
            shipment.address_pincode = summary.address.pincode


def record_calls(session: Session, tenant_ref: str, buffer: list[CallRecord] | None) -> None:
    """Persist HTTP call metadata (never bodies) collected by the client's on_call callback."""
    if not buffer:
        return
    for call in buffer:
        session.add(
            TmsCall(
                tenant_ref=tenant_ref,
                endpoint_name=call.endpoint_name,
                method=call.method,
                status_code=call.status_code,
                attempt=call.attempt,
                latency_ms=call.latency_ms,
                rate_limited=call.rate_limited,
                idempotency_key=call.idempotency_key,
            )
        )
    buffer.clear()


class TmsExecutor:
    """ActionExecutor that really writes to the TMS - but only for DataSource.TMS cases."""

    def __init__(
        self,
        session: Session,
        client: TmsClient,
        *,
        clock: Callable[[], datetime] | None = None,
        call_buffer: list[CallRecord] | None = None,
        durable: bool = True,
    ) -> None:
        self.session = session
        self.client = client
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.call_buffer = call_buffer
        self.durable = durable  # commit the outbox row before calling the TMS

    def _now(self) -> datetime:
        ts = self.clock()
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts

    # ---------- public API ----------

    def execute(self, case: NdrCase, action: WritebackAction, payload: dict) -> ExecutionResult:
        shipment = self.session.get(Shipment, case.shipment_id)
        body = tms_payload(action, payload)

        row = self.session.execute(
            select(TmsWriteback).where(TmsWriteback.ndr_case_id == case.id, TmsWriteback.action == action)
        ).scalar_one_or_none()
        if row is not None and row.status in _DONE_STATUSES:
            # Already done once for this case: never write the same action twice.
            link = shipment.payment_link if action == WritebackAction.PAYMENT_MODE else None
            return ExecutionResult(succeeded=True, payment_link=link)

        if row is None:
            outcome = self._anchor_outcome(case, action)
            row = TmsWriteback(
                ndr_case_id=case.id,
                outcome_id=outcome.id,
                data_source=case.data_source,
                action=action,
                idempotency_key=make_idempotency_key(case.ndr_id, action.value, body),
                request_payload=body,
                status=WritebackStatus.PENDING,
            )
            self.session.add(row)
            self.session.flush()

        # Safety rule: demo and harness data must never reach the TMS.
        if case.data_source != DataSource.TMS:
            row.status = WritebackStatus.SIMULATED
            row.completed_at = self._now()
            add_event(self.session, shipment.id, "WRITEBACK_SIMULATED", EventActor.SYSTEM,
                      ndr_case_id=case.id, data={"action": action.value})
            self.session.flush()
            return ExecutionResult(succeeded=True)

        add_event(self.session, shipment.id, "WRITEBACK_ATTEMPT", EventActor.SYSTEM,
                  ndr_case_id=case.id, data={"action": action.value})
        if self.durable:
            self.session.commit()  # the outbox row is saved BEFORE the TMS is called
        return self._send(row, case, shipment)

    def retry(self, row: TmsWriteback) -> ExecutionResult:
        """Background retry of an earlier ambiguous / unavailable write, with the SAME Idempotency-Key."""
        if row.status in _DONE_STATUSES or row.status in {WritebackStatus.FAILED, WritebackStatus.DEAD}:
            return ExecutionResult(succeeded=row.status in _DONE_STATUSES)
        case = self.session.get(NdrCase, row.ndr_case_id)
        if case.data_source != DataSource.TMS or row.data_source != DataSource.TMS:
            row.status = WritebackStatus.SIMULATED
            return ExecutionResult(succeeded=True)
        shipment = self.session.get(Shipment, case.shipment_id)
        return self._send(row, case, shipment)

    # ---------- internals ----------

    def _anchor_outcome(self, case: NdrCase, action: WritebackAction) -> Outcome:
        """Every outbox row points at an outcome. Normally it's the committed one for this action."""
        wanted = _OUTCOME_FOR_ACTION[action]
        committed = self.session.execute(
            select(Outcome).where(Outcome.ndr_case_id == case.id, Outcome.status == OutcomeStatus.COMMITTED)
        ).scalar_one_or_none()
        if committed is not None and committed.type == wanted:
            return committed
        # e.g. STOP after a re-attempt was already committed: a second COMMITTED outcome is not allowed,
        # so record a PROPOSED one purely to anchor this write-back.
        anchor = Outcome(
            ndr_case_id=case.id,
            type=wanted,
            payload={},
            source=DecisionSource.SYSTEM,
            status=OutcomeStatus.PROPOSED,
            policy_decision={"rule": "writeback_anchor"},
        )
        self.session.add(anchor)
        self.session.flush()
        return anchor

    def _send(self, row: TmsWriteback, case: NdrCase, shipment: Shipment) -> ExecutionResult:
        now = self._now()
        row.status = WritebackStatus.IN_FLIGHT
        row.attempts += 1
        self.session.flush()
        try:
            result = self.client.perform_write(row.action.value, shipment.awb, row.request_payload, row.idempotency_key)
        except TmsUnavailable as exc:
            return self._schedule_retry(row, case, shipment, exc.status_code, "UNAVAILABLE", str(exc))
        except TmsError as exc:
            row.status = WritebackStatus.FAILED
            row.last_http_status = exc.status_code
            row.last_error = str(exc)[:300]
            row.completed_at = now
            add_event(self.session, shipment.id, "WRITEBACK_FAILED", EventActor.TMS, ndr_case_id=case.id,
                      data={"action": row.action.value, "error_code": exc.error_code, "http_status": exc.status_code})
            self._finish()
            return ExecutionResult(succeeded=False, error_code=exc.error_code or f"HTTP_{exc.status_code}")

        if result.status in ("SUCCEEDED", "RECONCILED") and result.summary is not None:
            row.status = WritebackStatus.SUCCEEDED
            row.completed_at = now
            row.last_error = None
            row.response_summary = {**summary_digest(result.summary), "result": result.status}
            mirror_summary(shipment, result.summary)
            if row.action == WritebackAction.OPT_OUT and shipment.customer_phone_hash:
                pref = self.session.execute(
                    select(ContactPreference).where(ContactPreference.phone_hash == shipment.customer_phone_hash)
                ).scalar_one_or_none()
                if pref is not None:
                    pref.tms_opt_out_synced = True
            add_event(self.session, shipment.id, "WRITEBACK_SUCCEEDED", EventActor.TMS, ndr_case_id=case.id,
                      data={"action": row.action.value, "result": result.status})
            self._finish()
            return ExecutionResult(succeeded=True, payment_link=result.summary.payment_link)

        return self._schedule_retry(row, case, shipment, None, "AMBIGUOUS", "No response from TMS; outcome unknown")

    def _schedule_retry(self, row, case, shipment, http_status, code, message) -> ExecutionResult:
        now = self._now()
        row.last_http_status = http_status
        row.last_error = message[:300]
        if row.attempts >= MAX_WRITEBACK_ATTEMPTS:
            row.status = WritebackStatus.DEAD
            row.completed_at = now
            add_event(self.session, shipment.id, "WRITEBACK_DEAD", EventActor.SYSTEM, ndr_case_id=case.id,
                      data={"action": row.action.value, "attempts": row.attempts})
        else:
            row.status = WritebackStatus.RETRY_SCHEDULED
            row.next_attempt_at = now + RETRY_DELAY
            dedupe = f"writeback:{row.id}"
            already_queued = self.session.execute(
                select(Job).where(Job.dedupe_key == dedupe, Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
            ).scalar_one_or_none()
            if already_queued is None:
                self.session.add(Job(type=WRITEBACK_RETRY_JOB, payload={"writeback_id": str(row.id)},
                                     run_at=row.next_attempt_at, status=JobStatus.QUEUED, dedupe_key=dedupe))
            add_event(self.session, shipment.id, "WRITEBACK_RETRY_SCHEDULED", EventActor.SYSTEM, ndr_case_id=case.id,
                      data={"action": row.action.value, "reason": code, "attempts": row.attempts})
        self._finish()
        return ExecutionResult(succeeded=False, error_code=code)

    def _finish(self) -> None:
        record_calls(self.session, self.client_tenant_ref, self.call_buffer)
        self.session.flush()

    @property
    def client_tenant_ref(self) -> str:
        return getattr(self.client, "_tenant_ref", "unknown")