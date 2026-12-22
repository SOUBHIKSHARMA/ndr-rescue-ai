"""Append-only shipment timeline helper. Strips obvious PII keys before storing."""
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.enums import EventActor
from app.models.shipments import ShipmentEvent

_BLOCKED_PII_KEYS = {
    "name",
    "customer_name",
    "phone",
    "customer_phone",
    "address",
    "address_line1",
    "line1",
    "landmark",
    "pincode",
    "email",
    "payment_link",
}


def _scrub_data(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if data is None:
        return None
    return {k: v for k, v in data.items() if k.lower() not in _BLOCKED_PII_KEYS}


def add_event(
    session: Session,
    shipment_id: uuid.UUID,
    event_type: str,
    actor: EventActor,
    *,
    ndr_case_id: uuid.UUID | None = None,
    actor_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> ShipmentEvent:
    """Append a single PII-free event row to shipment_events."""
    event = ShipmentEvent(
        shipment_id=shipment_id,
        ndr_case_id=ndr_case_id,
        type=event_type,
        actor=actor,
        actor_id=actor_id,
        data=_scrub_data(data),
    )
    session.add(event)
    return event