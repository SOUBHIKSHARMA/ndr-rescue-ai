"""Tests for NDR intake (sync.py) using a fake client and the rollback db_session fixture."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.enums import DataSource, ReasonCode
from app.models.ops import SyncRun
from app.models.shipments import NdrCase, Shipment, ShipmentEvent
from app.safety.pii import hash_phone, phone_last4
from app.services.sync import ingest_ndr, sync_open_ndrs
from app.tms.client import CallRecord, TmsUnavailable
from app.tms.contracts import NdrRecord

TENANT = "test-sync-tenant"
SALT = "test-salt-abc"


def _ndr(ndr_id: str, awb: str, reason: str = "ADDRESS_ISSUE", phone: str = "9876543210") -> NdrRecord:
    return NdrRecord.model_validate(
        {
            "ndr_id": ndr_id,
            "awb": awb,
            "brand": "DemoBrand",
            "reason_code": reason,
            "courier_remark": "Not available",
            "attempt_no": 1,
            "attempted_at": "2026-12-22T10:00:00+00:00",
            "payment_mode": "COD",
            "cod_amount": 999,
            "customer": {"name": "Synthetic User", "phone": phone, "preferred_language": "en"},
            "address": {"line1": "10 Sample St", "city": "Bengaluru", "pincode": "560034"},
            "items": [{"sku": "S1", "name": "Item", "qty": 1}],
        }
    )


class FakeClient:
    def __init__(self, records: list[NdrRecord], fail_after: int | None = None, calls: list[CallRecord] | None = None):
        self._records = records
        self._fail_after = fail_after
        self._calls = calls

    def iter_ndrs(self, status: str = "open", per_page: int = 50):
        for i, rec in enumerate(self._records):
            if self._fail_after is not None and i >= self._fail_after:
                raise TmsUnavailable("ndr.list", "Simulated mid-run failure", status_code=503)
            if self._calls is not None and i % per_page == 0:
                self._calls.append(CallRecord("ndr.list", "GET", 200, 1, 20, False, None))
            yield rec


def test_ingest_creates_shipment_case_sla_and_event(db_session):
    now = datetime(2026, 12, 22, 10, 5, tzinfo=timezone.utc)
    rec = _ndr("NDR-1", "AWB-1")
    case, created = ingest_ndr(db_session, rec, data_source=DataSource.TMS, tenant_ref=TENANT, now=now, phone_salt=SALT)

    assert created is True
    assert case.sla_deadline_at == rec.attempted_at + timedelta(minutes=30)

    ship = db_session.execute(select(Shipment).where(Shipment.awb == "AWB-1", Shipment.tenant_ref == TENANT)).scalar_one()
    events = db_session.execute(select(ShipmentEvent).where(ShipmentEvent.shipment_id == ship.id)).scalars().all()
    assert len(events) == 1
    assert events[0].type == "NDR_RECEIVED"
    assert "name" not in (events[0].data or {})
    assert "phone" not in (events[0].data or {})


def test_resync_is_idempotent_no_duplicate_cases_or_events(db_session):
    now = datetime(2026, 12, 22, 10, 5, tzinfo=timezone.utc)
    records = [_ndr("NDR-1", "AWB-1"), _ndr("NDR-2", "AWB-2")]

    run1 = sync_open_ndrs(db_session, FakeClient(records), tenant_ref=TENANT, phone_salt=SALT, now=now, commit=False)
    run2 = sync_open_ndrs(db_session, FakeClient(records), tenant_ref=TENANT, phone_salt=SALT, now=now, commit=False)

    assert run1.status == "SUCCEEDED"
    assert run1.new_cases == 2
    assert run2.status == "SUCCEEDED"
    assert run2.records_upserted == 2
    assert run2.new_cases == 0

    cases = db_session.execute(select(NdrCase).where(NdrCase.tenant_ref == TENANT)).scalars().all()
    assert len(cases) == 2


def test_unknown_reason_code_maps_to_other(db_session):
    now = datetime(2026, 12, 22, 10, 5, tzinfo=timezone.utc)
    case, _ = ingest_ndr(
        db_session,
        _ndr("NDR-UNK", "AWB-UNK", reason="BRAND_NEW_REASON"),
        data_source=DataSource.TMS,
        tenant_ref=TENANT,
        now=now,
        phone_salt=SALT,
    )
    assert case.reason_code == ReasonCode.OTHER


def test_phone_hash_is_stable_salted_and_stores_last4(db_session):
    now = datetime(2026, 12, 22, 10, 5, tzinfo=timezone.utc)
    ingest_ndr(
        db_session,
        _ndr("NDR-P1", "AWB-P1", phone="+91 98765-43210"),
        data_source=DataSource.TMS,
        tenant_ref=TENANT,
        now=now,
        phone_salt=SALT,
    )
    ship = db_session.execute(select(Shipment).where(Shipment.awb == "AWB-P1", Shipment.tenant_ref == TENANT)).scalar_one()
    assert ship.phone_last4 == "3210"
    assert ship.customer_phone_hash == hash_phone("9876543210", SALT)
    assert hash_phone("9876543210", "salt-a") != hash_phone("9876543210", "salt-b")
    assert phone_last4("+91 98765-43210") == "3210"


def test_mid_run_failure_marks_failed_and_keeps_committed_page(db_session):
    now = datetime(2026, 12, 22, 10, 5, tzinfo=timezone.utc)
    records = [_ndr(f"NDR-F{i}", f"AWB-F{i}") for i in range(4)]
    calls: list[CallRecord] = []
    client = FakeClient(records, fail_after=3, calls=calls)

    run = sync_open_ndrs(
        db_session,
        client,
        tenant_ref=TENANT,
        phone_salt=SALT,
        now=now,
        call_buffer=calls,
        per_page=2,
        commit=False,
    )
    assert run.status == "FAILED"
    assert run.records_upserted == 3
    assert run.new_cases == 3
    assert run.pages_fetched == 2
    assert run.error is not None

    stored_run = db_session.execute(select(SyncRun).where(SyncRun.id == run.id)).scalar_one()
    assert stored_run.status == "FAILED"