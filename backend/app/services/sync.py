"""NDR intake: upsert open NDRs from the TMS into shipments/ndr_cases with timeline and call audit."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import CaseStatus, DataSource, EventActor, ReasonCode
from app.models.ops import SyncRun, TmsCall
from app.models.shipments import NdrCase, Shipment
from app.safety.pii import hash_phone, phone_last4
from app.services.timeline import add_event
from app.tms.client import CallRecord, TmsClient, TmsError
from app.tms.contracts import NdrRecord


def _map_reason_code(raw: str | None) -> ReasonCode:
    if not raw:
        return ReasonCode.OTHER
    try:
        return ReasonCode(raw.strip().upper())
    except ValueError:
        return ReasonCode.OTHER


def ingest_ndr(
    session: Session,
    record: NdrRecord,
    *,
    data_source: DataSource,
    tenant_ref: str,
    now: datetime,
    phone_salt: str,
) -> tuple[NdrCase, bool]:
    """Upsert one Shipment + NdrCase from an NdrRecord. Returns (case, created)."""
    shipment = session.execute(
        select(Shipment).where(
            Shipment.data_source == data_source,
            Shipment.tenant_ref == tenant_ref,
            Shipment.awb == record.awb,
        )
    ).scalar_one_or_none()

    phone = record.customer.phone or ""
    p_hash = hash_phone(phone, phone_salt) if phone else None
    p_last4 = phone_last4(phone) if phone else None

    if shipment is None:
        shipment = Shipment(
            data_source=data_source,
            tenant_ref=tenant_ref,
            awb=record.awb,
        )
        session.add(shipment)

    shipment.brand = record.brand
    shipment.payment_mode = record.payment_mode
    shipment.cod_amount = record.cod_amount
    shipment.customer_name = record.customer.name
    shipment.customer_phone = record.customer.phone
    shipment.customer_phone_hash = p_hash
    shipment.phone_last4 = p_last4
    shipment.preferred_language = record.customer.preferred_language
    shipment.address_line1 = record.address.line1
    shipment.address_city = record.address.city
    shipment.address_pincode = record.address.pincode
    shipment.raw_payload = record.model_dump(mode="json")
    shipment.last_synced_at = now
    session.flush()

    case = session.execute(
        select(NdrCase).where(
            NdrCase.data_source == data_source,
            NdrCase.tenant_ref == tenant_ref,
            NdrCase.ndr_id == record.ndr_id,
        )
    ).scalar_one_or_none()

    created = case is None
    reason = _map_reason_code(record.reason_code)
    sla_deadline = (record.attempted_at + timedelta(minutes=30)) if record.attempted_at else None

    if case is None:
        case = NdrCase(
            shipment_id=shipment.id,
            data_source=data_source,
            tenant_ref=tenant_ref,
            ndr_id=record.ndr_id,
            attempt_no=record.attempt_no,
            attempted_at=record.attempted_at,
            reason_code=reason,
            courier_remark=record.courier_remark,
            status=CaseStatus.NEW,
            sla_deadline_at=sla_deadline,
        )
        session.add(case)
        session.flush()
        add_event(
            session,
            shipment.id,
            "NDR_RECEIVED",
            EventActor.TMS,
            ndr_case_id=case.id,
            data={"reason_code": reason.value, "attempt_no": record.attempt_no},
        )
    else:
        case.attempt_no = record.attempt_no
        case.attempted_at = record.attempted_at
        case.reason_code = reason
        case.courier_remark = record.courier_remark
        if sla_deadline is not None:
            case.sla_deadline_at = sla_deadline
        session.flush()

    return case, created


def _flush_calls(session: Session, run: SyncRun, tenant_ref: str, call_buffer: list[CallRecord]) -> None:
    if not call_buffer:
        return
    rows = []
    for c in call_buffer:
        rows.append(
            TmsCall(
                tenant_ref=tenant_ref,
                endpoint_name=c.endpoint_name,
                method=c.method,
                status_code=c.status_code,
                attempt=c.attempt,
                latency_ms=c.latency_ms,
                rate_limited=c.rate_limited,
                idempotency_key=c.idempotency_key,
            )
        )
        if c.attempt > 1:
            run.retries += 1
        if c.rate_limited:
            run.rate_limited_count += 1
        if c.status_code is not None and c.status_code >= 500:
            run.server_error_count += 1
    session.add_all(rows)
    call_buffer.clear()


def sync_open_ndrs(
    session: Session,
    client: TmsClient,
    *,
    tenant_ref: str,
    phone_salt: str,
    now: datetime | None = None,
    call_buffer: list[CallRecord] | None = None,
    per_page: int = 50,
    commit: bool = True,
) -> SyncRun:
    """Poll open NDRs page by page, commit per page, and record SyncRun + TmsCall metadata."""
    ts = now or datetime.now(timezone.utc)
    run = SyncRun(tenant_ref=tenant_ref, status="RUNNING", started_at=ts)
    session.add(run)
    session.flush()
    if commit:
        session.commit()

    page_count = 0
    in_page = 0

    try:
        for record in client.iter_ndrs(status="open", per_page=per_page):
            _, created = ingest_ndr(
                session,
                record,
                data_source=DataSource.TMS,
                tenant_ref=tenant_ref,
                now=ts,
                phone_salt=phone_salt,
            )
            run.records_upserted += 1
            if created:
                run.new_cases += 1
            in_page += 1

            if in_page >= per_page:
                page_count += 1
                run.pages_fetched = page_count
                in_page = 0
                if call_buffer is not None:
                    _flush_calls(session, run, tenant_ref, call_buffer)
                if commit:
                    session.commit()
                else:
                    session.flush()

        if in_page > 0:
            page_count += 1
        run.pages_fetched = page_count
        run.status = "SUCCEEDED"
    except TmsError as exc:
        if in_page > 0:
            page_count += 1
        run.pages_fetched = page_count
        run.status = "FAILED"
        run.error = str(exc)[:300]
    finally:
        run.finished_at = datetime.now(timezone.utc)
        if call_buffer is not None:
            _flush_calls(session, run, tenant_ref, call_buffer)
        if commit:
            session.commit()
        else:
            session.flush()

    return run