"""Rule-based message interpreter (deterministic; Claude sits behind this in S7)."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from app.models.enums import ConversationStage
from app.safety.guard import is_abusive, is_compensation_request
from app.safety.optout import is_stop

IST = ZoneInfo("Asia/Kolkata")

_WEEKDAYS: dict[str, int] = {
    "monday": 0, "mon": 0, "somwar": 0, "सोमवार": 0,
    "tuesday": 1, "tue": 1, "mangalwar": 1, "मंगलवार": 1,
    "wednesday": 2, "wed": 2, "budhwar": 2, "बुधवार": 2,
    "thursday": 3, "thu": 3, "guruwar": 3, "गुरुवार": 3,
    "friday": 4, "fri": 4, "shukrawar": 4, "शुक्रवार": 4,
    "saturday": 5, "sat": 5, "shaniwar": 5, "शनिवार": 5,
    "sunday": 6, "sun": 6, "raviwar": 6, "रविवार": 6, "ஞாயிறு": 6,
}

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_PREPAID_TERMS = ("online", "upi", "pay online", "link", "prepaid", "card", "ऑनलाइन", "ஆன்லைன்")
_NEVER_ORDERED_TERMS = (
    "never ordered", "didn't order", "did not order", "not my order",
    "maine order nahi kiya", "order nahi kiya", "मैंने ऑर्डर नहीं किया", "நான் ஆர்டர் செய்யவில்லை",
)
_REFUSE_TERMS = (
    "don't want", "dont want", "cancel", "return it", "return", "rto",
    "nahi chahiye", "नहीं चाहिए", "वापस", "வேண்டாம்", "திருப்பி",
)
_ADDRESS_CUES = (
    "address", "flat", "house", "h.no", "near", "landmark", "opposite", "opp",
    "behind", "pincode", "pin code", "makan", "पता", "मकान", "முகவரி", "வீடு",
)
_AFFIRM_TERMS = {"yes", "yeah", "yep", "haan", "ha", "ji", "ok", "okay", "sure", "sari", "seri", "ஆம்", "हां", "हाँ"}
_DENY_TERMS = {"no", "nope", "nah", "nahi", "nahin", "illa", "illai", "नहीं", "இல்லை"}
_DELIVERY_VOCAB = (
    "order", "delivery", "deliver", "parcel", "package", "slot", "day", "time",
    "address", "pin", "pay", "cod", "cash", "return", "cancel", "courier", "book",
    "today", "tomorrow", "kal", "parso", "aaj", "morning", "afternoon", "evening",
)

_PIN5_OR_6_RE = re.compile(r"(?<!\d)\d{5,6}(?!\d)")
_MENU_RE = re.compile(r"^\s*([1-4])\s*[.)]?\s*$")
_DMY_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})\b")
_DM_WORD_RE = re.compile(r"\b(\d{1,2})\s+([a-z]{3,9})\b", flags=re.IGNORECASE)


@dataclass(frozen=True)
class Intent:
    kind: str
    target_date: date | None = None
    slot: str | None = None
    menu_choice: int | None = None


def _to_ist_date(now: datetime) -> date:
    dt = now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)
    return dt.date()


def extract_slot(text: str) -> str | None:
    low = (text or "").lower()
    if any(k in low for k in ("morning", "subah", "सुबह", "kaalai", "காலை")):
        return "morning"
    if any(k in low for k in ("afternoon", "dopahar", "दोपहर", "madhiyam", "மதியம்")):
        return "afternoon"
    if any(k in low for k in ("evening", "shaam", "शाम", "maalai", "மாலை")):
        return "evening"
    return None


def extract_date(text: str, now: datetime) -> date | None:
    low = (text or "").lower()
    today = _to_ist_date(now)

    if any(k in low for k in ("day after tomorrow", "day after", "parso", "परसों", "நாளை மறுநாள்")):
        return today + timedelta(days=2)
    if any(k in low for k in ("tomorrow", "naalaikku", "naalai", "நாளை")) or re.search(r"\bkal\b", low) or "कल" in low:
        return today + timedelta(days=1)
    if any(k in low for k in ("today", "आज", "இன்று")) or re.search(r"\baaj\b", low):
        return today

    for name, wd in _WEEKDAYS.items():
        matched = (re.search(rf"\b{re.escape(name)}\b", low) is not None) if name.isascii() else (name in low)
        if matched:
            delta = (wd - today.weekday()) % 7
            return today + timedelta(days=delta)

    m_word = _DM_WORD_RE.search(low)
    if m_word and m_word.group(2).lower() in _MONTHS:
        day_n = int(m_word.group(1))
        month_n = _MONTHS[m_word.group(2).lower()]
        try:
            cand = date(today.year, month_n, day_n)
            if cand < today - timedelta(days=180):
                cand = date(today.year + 1, month_n, day_n)
            return cand
        except ValueError:
            pass

    m_dmy = _DMY_RE.search(low)
    if m_dmy:
        day_n, month_n = int(m_dmy.group(1)), int(m_dmy.group(2))
        try:
            return date(today.year, month_n, day_n)
        except ValueError:
            pass

    return None


def interpret(text: str, stage: ConversationStage, now: datetime) -> Intent:
    raw = (text or "").strip()
    low = raw.lower()

    if is_stop(raw):
        return Intent("STOP")
    if is_abusive(raw):
        return Intent("ABUSE")
    if is_compensation_request(raw):
        return Intent("COMPENSATION")

    if stage == ConversationStage.COLLECTING_ADDRESS and not _MENU_RE.match(raw):
        if any(t in low for t in _REFUSE_TERMS):
            return Intent("REFUSE")
        return Intent("ADDRESS")

    if _PIN5_OR_6_RE.search(raw) or any(c in low for c in _ADDRESS_CUES):
        return Intent("ADDRESS")

    m_menu = _MENU_RE.match(raw)
    if m_menu:
        return Intent("MENU_CHOICE", menu_choice=int(m_menu.group(1)))

    if any(t in low for t in _PREPAID_TERMS):
        return Intent("PREPAID")

    if any(t in low for t in _NEVER_ORDERED_TERMS):
        return Intent("NEVER_ORDERED")

    if any(t in low for t in _REFUSE_TERMS):
        return Intent("REFUSE")

    t_date = extract_date(raw, now)
    t_slot = extract_slot(raw)
    if t_date is not None or t_slot is not None:
        return Intent("RESCHEDULE", target_date=t_date, slot=t_slot)

    tokens = set(re.findall(r"[^\s,.!?]+", low))
    if tokens and tokens.issubset(_AFFIRM_TERMS):
        return Intent("AFFIRM")
    if tokens and tokens.issubset(_DENY_TERMS):
        return Intent("DENY")

    if any(v in low for v in _DELIVERY_VOCAB):
        return Intent("UNCLEAR")

    return Intent("OFF_TOPIC")