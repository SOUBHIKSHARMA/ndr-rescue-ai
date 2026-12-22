"""Pure reconciliation check: did a lost-response write already land on the shipment?"""
from app.tms.contracts import ShipmentSummary


def is_applied(action: str, summary: ShipmentSummary, payload: dict) -> bool:
    """Return True if the TMS shipment summary already shows the intended action."""
    act = action.strip().upper()
    if act == "REATTEMPT":
        if summary.next_attempt is None:
            return False
        target_date = str(payload.get("date", "")).strip()
        target_slot = str(payload.get("slot", "")).strip()
        return summary.next_attempt.date.isoformat() == target_date and summary.next_attempt.slot == target_slot

    if act == "ADDRESS":
        if summary.address is None:
            return False
        same_pin = (summary.address.pincode or "").strip() == str(payload.get("pincode", "")).strip()
        same_line = (summary.address.line1 or "").strip().lower() == str(payload.get("line1", "")).strip().lower()
        return same_pin and same_line

    if act == "PAYMENT_MODE":
        return (summary.payment_mode or "").strip().lower() == "prepaid"

    if act == "RTO":
        return summary.status == "RTO_CONFIRMED"

    if act == "OPT_OUT":
        return summary.opted_out is True

    raise ValueError(f"Unknown write action for reconciliation: {action!r}")