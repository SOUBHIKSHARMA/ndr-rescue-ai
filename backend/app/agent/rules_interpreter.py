"""Rule-based message interpreter across EN/HI/Hinglish/TA/BN/TE (Claude sits behind this in S7)."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from app.models.enums import ConversationStage
from app.safety.guard import is_abusive, is_compensation_request
from app.safety.optout import is_stop

IST = ZoneInfo("Asia/Kolkata")

_WEEKDAYS: dict[str, int] = {
    "monday": 0, "mon": 0, "somwar": 0, "सोमवार": 0, "সোমবার": 0, "సోమవారం": 0,
    "tuesday": 1, "tue": 1, "mangalwar": 1, "मंगलवार": 1, "মঙ্গলবার": 1, "మంగళవారం": 1,
    "wednesday": 2, "wed": 2, "budhwar": 2, "बुधवार": 2, "বুধবার": 2, "బుధవారం": 2,
    "thursday": 3, "thu": 3, "guruwar": 3, "गुरुवार": 3, "বৃহস্পতিবার": 3, "గురువారం": 3,
    "friday": 4, "fri": 4, "shukrawar": 4, "शुक्रवार": 4, "শুক্রবার": 4, "శుక్రవారం": 4,
    "saturday": 5, "sat": 5, "shaniwar": 5, "शनिवार": 5, "শনিবার": 5, "శనివారం": 5,
    "sunday": 6, "sun": 6, "raviwar": 6, "रविवार": 6, "ஞாயிறு": 6, "রবিবার": 6, "ఆదివారం": 6,
    # Tamil weekday names
    "திங்கள்": 0, "செவ்வாய்": 1, "புதன்": 2, "வியாழன்": 3, "வெள்ளிக்கிழமை": 4, "சனிக்கிழமை": 5,
}

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_PREPAID_TERMS = (
    "online", "upi", "pay online", "link", "prepaid", "card", "gpay", "phonepe", "paytm",
    "transfer", "net banking", "netbanking", "neft", "imps",
    "ऑनलाइन", "यूपीआई", "ஆன்லைன்", "ஆன்லைன", "யுபிஐ", "செலுத்த", "অনলাইন", "ఆన్‌లైన్", "ఆన్లైన్",
)
_NEVER_ORDERED_TERMS = (
    "never ordered", "didn't order", "did not order", "not my order",
    "maine order nahi kiya", "order nahi kiya", "मैंने ऑर्डर नहीं किया", "ऑर्डर नहीं किया",
    "नहीं मंगवाया", "நான் ஆர்டர் செய்யவில்லை", "ஆர்டர் செய்யவில்லை", "ஆர்டர் பண்ணல",
    "আমি অর্ডার করিনি",
    "నేను ఆర్డర్ చేయలేదు",
)
_REFUSE_TERMS = (
    "don't want", "dont want", "cancel", "return it", "return", "rto",
    "nahi chahiye", "nahin chahiye", "nahi lena", "wapas", "vapas", "waapas", "lauta do", "send it back",
    "send back", "take it back", "नहीं चाहिए", "नहीं लेना", "वापस", "लौटा", "रद्द", "कैंसल", "வேண்டாம்", "திருப்பி", "ரத்து",
    "கேன்சல்",
    "লাগবে না", "ফেরত", "వద్దు", "వెనక్కి",
)
_ADDRESS_CUES = (
    "address", "flat", "house", "h.no", "near", "landmark", "opposite", "opp",
    "behind", "pincode", "pin code", "makan",
    "पता", "मकान",
    "முகவரி", "வீடு",
    "ঠিকানা", "বাড়ি",
    "చిరునామా", "ఇల్లు",
)
_AFFIRM_TERMS = {
    "yes", "yeah", "yep", "haan", "ha", "ji", "ok", "okay", "sure", "sari", "seri",
    "correct", "right", "exactly", "confirm", "confirmed", "please", "go", "ahead", "do", "it", "that",
    "i'm", "im", "i", "am", "definitely", "absolutely",
    "is", "sahi", "hai", "theek", "thik", "bilkul", "haanji", "kar", "karo", "do", "dijiye", "aamaam", "aama",
    "ஆம்", "ஆமாம்", "ஆமா", "சரி", "சரிதான்", "செய்யுங்கள்",
    "हां", "हाँ", "जी", "सही", "है", "ठीक", "बिल्कुल", "करें", "कर", "दो", "दीजिए",
    "হ্যাঁ", "ঠিক", "আছে", "అవును", "సరే",
}
# Question words: an off-topic question ("who won the match today?") must not be read as a booking.
_QUESTION_WORDS = (
    "who", "what", "which", "why", "how", "where", "weather", "score", "joke",
    "kaun", "kya", "kyun", "kyu", "kaise", "kahan", "kidhar",
    "कौन", "क्या", "क्यों", "कैसे", "कहाँ", "कहां",
    "யார்", "என்ன", "ஏன்", "எப்படி", "எங்கே",
    "কে", "কী", "কেন", "কীভাবে", "কোথায়",
    "ఎవరు", "ఏమిటి", "ఎందుకు", "ఎలా", "ఎక్కడ",
)
# Words that tie a message to this delivery; a question containing one of them is on-topic.
_DELIVERY_INTENT = (
    "deliver", "delivery", "parcel", "package", "order", "courier", "slot", "address", "pay", "cash", "cod",
    "return", "cancel", "reschedule", "bhej", "aayega", "aaoge", "aa sakte", "aa jao", "laao", "dena", "de do",
    "morning", "afternoon", "evening", "subah", "dopahar", "shaam",
    "डिलीवरी", "पार्सल", "ऑर्डर", "भेज", "आएगा", "पता", "सुबह", "दोपहर", "शाम",
    "டெலிவரி", "பார்சல்", "ஆர்டர்", "அனுப்ப", "முகவரி", "காலை", "மதியம்", "மாலை",
    "ডেলিভারি", "পার্সেল", "অর্ডার", "ঠিকানা", "డెలివరీ", "పార్సెల్", "ఆర్డర్", "చిరునామా",
)
_DENY_TERMS = {
    "no", "nope", "nah", "nahi", "nahin", "illa", "illai",
    "नहीं", "இல்லை", "না", "కాదు", "లేదు",
}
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


_CLOCK_RE = re.compile(r"\b(\d{1,2})(?::\d{2})?\s*(am|pm|baje|o'?clock)\b")
_RANGE_RE = re.compile(r"\b(?:from|between)\s+(\d{1,2})(?::\d{2})?\s*(?:to|and|-)\s*\d{1,2}\b")


def _slot_for_hour(hour: int, meridiem: str | None) -> str | None:
    if meridiem == "am":
        h = hour % 12
    elif meridiem == "pm":
        h = hour % 12 + 12
    else:  # "10 baje", "from 9 to 12": read 7-11 as morning, 12-6 as daytime/evening
        h = hour if 7 <= hour <= 12 else hour + 12 if 1 <= hour <= 6 else hour
    if 6 <= h < 12:
        return "morning"
    if 12 <= h < 16:
        return "afternoon"
    if 16 <= h <= 22:
        return "evening"
    return None


def extract_slot(text: str) -> str | None:
    """Slot words win ("kal shaam 7 baje" is evening); clock times and meal words are only a fallback."""
    slot = _slot_from_words(text)
    if slot:
        return slot
    low = (text or "").lower()
    clock = _CLOCK_RE.search(low)
    if clock:
        slot = _slot_for_hour(int(clock.group(1)), clock.group(2) if clock.group(2) in ("am", "pm") else None)
        if slot:
            return slot
    span = _RANGE_RE.search(low)
    if span:
        slot = _slot_for_hour(int(span.group(1)), None)
        if slot:
            return slot
    if any(k in low for k in ("after lunch", "lunch time", "lunchtime", "noon")):
        return "afternoon"
    return None


def _slot_from_words(text: str) -> str | None:
    low = (text or "").lower()
    if any(k in low for k in ("morning", "subah", "सुबह", "kaalai", "காலை", "সকাল", "sokaal", "ఉదయం")):
        return "morning"
    if any(k in low for k in ("afternoon", "dopahar", "दोपहर", "madhiyam", "மதியம்", "দুপুর", "dupur", "మధ్యాహ్నం", "madhyahnam")):
        return "afternoon"
    if any(k in low for k in ("evening", "shaam", "शाम", "maalai", "மாலை", "সন্ধ্যা", "বিকেল", "sondhya", "bikel", "సాయంత్రం", "saayantram")):
        return "evening"
    return None


def extract_date(text: str, now: datetime) -> date | None:
    low = (text or "").lower()
    today = _to_ist_date(now)

    # Whole words only: "Thursday after 5 pm" contains the letters "day after" but means Thursday.
    if re.search(r"\bday after\b|\bparso\b|\bporshu\b|\bellundi\b", low) or any(
        k in low for k in ("परसों", "நாளை மறுநாள்", "পরশু", "ఎల్లుండి")
    ):
        return today + timedelta(days=2)
    if (
        any(k in low for k in ("tomorrow", "tommorow", "tomorow", "tommorrow", "naalaikku", "naalai", "நாளை",
                               "আগামীকাল", "কাল", "kaal", "రేపు", "repu"))
        or re.search(r"\b(?:tmrw|tmw|tmr|tomo|2morrow|2moro)\b", low)
        or re.search(r"\bkal\b", low)
        or "कल" in low
    ):
        return today + timedelta(days=1)
    if any(k in low for k in ("today", "आज", "இன்று", "আজকে", "আজ", "aajke", "ఈరోజు", "eroju")) or re.search(r"\baaj\b", low):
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


def _is_off_topic_question(raw: str, low: str) -> bool:
    words = set(re.findall(r"[^\s,.!?]+", low))
    asks = "?" in raw or any((w in words) if w.isascii() else (w in low) for w in _QUESTION_WORDS)
    return asks and not any(term in low for term in _DELIVERY_INTENT)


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
    if _is_off_topic_question(raw, low) and (t_date is None or len(low.split()) > 3):
        return Intent("OFF_TOPIC")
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