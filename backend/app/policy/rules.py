"""Deterministic business rules (pure functions; inject `now` for instant tests)."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from app.models.enums import OutcomeType

IST = ZoneInfo("Asia/Kolkata")
VALID_SLOTS: tuple[str, ...] = ("morning", "afternoon", "evening")
SAME_DAY_CUTOFF_HOUR: dict[str, int] = {
    "morning": 10,
    "afternoon": 14,
    "evening": 18,
}
PINCODE_RE = re.compile(r"^[1-9][0-9]{5}$")


@dataclass(frozen=True)
class PolicyDecision:
    ok: bool
    reason: str


def _to_ist(now: datetime) -> datetime:
    if now.tzinfo is None:
        return now.replace(tzinfo=IST)
    return now.astimezone(IST)


def allowed_dates(now: datetime, days_ahead: int = 3) -> list[date]:
    """Return allowed delivery dates from today through today+days_ahead (IST), excluding Sundays."""
    today = _to_ist(now).date()
    return [
        today + timedelta(days=offset)
        for offset in range(days_ahead + 1)
        if (today + timedelta(days=offset)).weekday() != 6
    ]


def validate_reattempt(target_date: date, slot: str, now: datetime) -> PolicyDecision:
    """Validate re-attempt date, Sunday rule, slot name, and same-day cut-offs (IST)."""
    slot_norm = (slot or "").strip().lower()
    if slot_norm not in VALID_SLOTS:
        return PolicyDecision(False, "invalid_slot")
    if target_date.weekday() == 6:
        return PolicyDecision(False, "sunday_not_allowed")

    ist_now = _to_ist(now)
    today = ist_now.date()
    if target_date < today or target_date > today + timedelta(days=3):
        return PolicyDecision(False, "outside_window")

    if target_date == today:
        cutoff = SAME_DAY_CUTOFF_HOUR[slot_norm]
        if ist_now.hour >= cutoff:
            return PolicyDecision(False, "past_cutoff")

    return PolicyDecision(True, "ok")


def missing_address_fields(parts: dict[str, str | None]) -> list[str]:
    """Return the list of missing required address fields."""
    missing = []
    if not (parts.get("line1") or "").strip():
        missing.append("house/flat number")
    if not (parts.get("landmark") or "").strip():
        missing.append("landmark")
    if not (parts.get("pincode") or "").strip():
        missing.append("6-digit pincode")
    return missing


def can_commit(committed_outcome: OutcomeType | None) -> bool:
    """A case may have at most ONE committed outcome."""
    return committed_outcome is None


def rto_allowed(committed_outcome: OutcomeType | None) -> bool:
    """RTO is blocked once a reschedule/RTO/opt-out is already committed (TMS returns 409)."""
    return committed_outcome is None