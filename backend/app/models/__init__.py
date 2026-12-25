"""Importing this package registers every table on Base.metadata (Alembic relies on this)."""
from app.models.credentials import TenantCredential
from app.models.conversations import ContactPreference, Conversation, Message, Outcome
from app.models.ops import Job, LlmCall, Operator, SyncRun, TmsCall, TmsWriteback
from app.models.shipments import NdrCase, Shipment, ShipmentEvent

__all__ = [
    "TenantCredential",
    "ContactPreference", "Conversation", "Message", "Outcome",
    "Job", "LlmCall", "Operator", "SyncRun", "TmsCall", "TmsWriteback",
    "NdrCase", "Shipment", "ShipmentEvent",
]