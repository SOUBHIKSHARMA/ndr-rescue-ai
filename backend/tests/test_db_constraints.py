"""The database itself must refuse unsafe data, even if application code has a bug."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import Conversation, NdrCase, Outcome, Shipment, TmsWriteback
from app.models.enums import (
    Channel, DataSource, DecisionSource, OutcomeStatus, OutcomeType, ReasonCode, WritebackAction,
)

TENANT = "test-tenant"


def make_case(session, awb="TEST-AWB-1", source=DataSource.TMS):
    shipment = Shipment(data_source=source, tenant_ref=TENANT, awb=awb)
    session.add(shipment)
    session.flush()
    case = NdrCase(
        shipment_id=shipment.id, data_source=source, tenant_ref=TENANT,
        ndr_id=f"NDR-{awb}", reason_code=ReasonCode.CUSTOMER_NOT_REACHABLE,
    )
    session.add(case)
    session.flush()
    return shipment, case


def make_outcome(case, status):
    return Outcome(
        ndr_case_id=case.id, type=OutcomeType.RESCHEDULE, source=DecisionSource.AI,
        status=status, payload={"date": "2026-12-23", "slot": "evening"},
    )


def test_unknown_data_source_rejected_by_database(db_session):
    with pytest.raises(IntegrityError):
        db_session.execute(
            text("INSERT INTO shipments (id, data_source, tenant_ref, awb) "
                 "VALUES (gen_random_uuid(), 'PROD', :t, 'X-1')"),
            {"t": TENANT},
        )


def test_data_source_is_required(db_session):
    db_session.add(Shipment(tenant_ref=TENANT, awb="X-2"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_same_awb_twice_in_one_tenant_rejected(db_session):
    make_case(db_session, awb="DUP-1")
    db_session.add(Shipment(data_source=DataSource.TMS, tenant_ref=TENANT, awb="DUP-1"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_same_awb_allowed_in_different_data_sources(db_session):
    make_case(db_session, awb="SHARED-1", source=DataSource.TMS)
    make_case(db_session, awb="SHARED-1", source=DataSource.DEMO)  # must not raise


def test_only_one_committed_outcome_per_case(db_session):
    _, case = make_case(db_session)
    db_session.add_all([make_outcome(case, OutcomeStatus.COMMITTED), make_outcome(case, OutcomeStatus.PROPOSED)])
    db_session.flush()  # one committed + one proposed is fine
    db_session.add(make_outcome(case, OutcomeStatus.COMMITTED))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_reminder_count_cannot_exceed_one(db_session):
    _, case = make_case(db_session)
    conversation = Conversation(ndr_case_id=case.id, channel=Channel.SIMULATED)
    db_session.add(conversation)
    db_session.flush()
    conversation.reminder_count = 1
    db_session.flush()  # one reminder is allowed
    conversation.reminder_count = 2
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_only_one_writeback_per_case_and_action(db_session):
    _, case = make_case(db_session)
    first, second = make_outcome(case, OutcomeStatus.COMMITTED), make_outcome(case, OutcomeStatus.PROPOSED)
    db_session.add_all([first, second])
    db_session.flush()
    db_session.add(TmsWriteback(
        ndr_case_id=case.id, outcome_id=first.id, data_source=DataSource.TMS,
        action=WritebackAction.REATTEMPT, idempotency_key="key-a", request_payload={},
    ))
    db_session.flush()
    db_session.add(TmsWriteback(
        ndr_case_id=case.id, outcome_id=second.id, data_source=DataSource.TMS,
        action=WritebackAction.REATTEMPT, idempotency_key="key-b", request_payload={},
    ))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_idempotency_key_is_unique(db_session):
    _, case_a = make_case(db_session, awb="IDEM-A")
    _, case_b = make_case(db_session, awb="IDEM-B")
    outcome_a, outcome_b = make_outcome(case_a, OutcomeStatus.COMMITTED), make_outcome(case_b, OutcomeStatus.COMMITTED)
    db_session.add_all([outcome_a, outcome_b])
    db_session.flush()
    db_session.add(TmsWriteback(
        ndr_case_id=case_a.id, outcome_id=outcome_a.id, data_source=DataSource.TMS,
        action=WritebackAction.REATTEMPT, idempotency_key="same-key", request_payload={},
    ))
    db_session.flush()
    db_session.add(TmsWriteback(
        ndr_case_id=case_b.id, outcome_id=outcome_b.id, data_source=DataSource.TMS,
        action=WritebackAction.REATTEMPT, idempotency_key="same-key", request_payload={},
    ))
    with pytest.raises(IntegrityError):
        db_session.flush()