"""Abuse detection and forbidden-promise guards across EN/HI/Hinglish/TA/BN/MR/TE."""
from pathlib import Path
import re

_ABUSE_FILE = Path(__file__).with_name("abuse_terms.txt")

COMPENSATION_TERMS: tuple[str, ...] = (
    # EN / Hinglish
    "refund",
    "money back",
    "paisa wapas",
    "paise wapas",
    "discount",
    "cashback",
    "coupon",
    "voucher",
    "free delivery",
    "compensation",
    # Hindi
    "रिफंड",
    "पैसे वापस",
    "छूट",
    "डिस्काउंट",
    # Tamil
    "பணம் திரும்ப",
    "தள்ளுபடி",
    "ரீஃபண்ட்",
    # Bangla
    "রিফান্ড",
    "টাকা ফেরত",
    "ডিসকাউন্ট",
    "ছাড়",
    # Marathi
    "परतावा",
    "पैसे परत",
    "सवलत",
    # Telugu
    "రీఫండ్",
    "డబ్బు వెనక్కి",
    "డిస్కౌంట్",
    "తగ్గింపు",
)

OUTBOUND_FORBIDDEN_TERMS: tuple[str, ...] = COMPENSATION_TERMS + (
    "% off",
    "percent off",
    "waive",
)

_ASCII_WORD_RE = re.compile(r"^[a-z0-9 ]+$")


def _load_abuse_terms() -> tuple[str, ...]:
    if not _ABUSE_FILE.exists():
        return ()
    terms = []
    for line in _ABUSE_FILE.read_text(encoding="utf-8").splitlines():
        item = line.strip().lower()
        if item and not item.startswith("#"):
            terms.append(item)
    return tuple(terms)


ABUSE_TERMS: tuple[str, ...] = _load_abuse_terms()


def _matches_term(text_lower: str, term: str) -> bool:
    if _ASCII_WORD_RE.match(term):
        return re.search(rf"\b{re.escape(term)}\b", text_lower) is not None
    return term in text_lower


def is_abusive(text: str) -> bool:
    low = (text or "").lower()
    return any(_matches_term(low, term) for term in ABUSE_TERMS)


def is_compensation_request(text: str) -> bool:
    low = (text or "").lower()
    return any(_matches_term(low, term) for term in COMPENSATION_TERMS)


def outbound_violations(text: str) -> list[str]:
    low = (text or "").lower()
    return [term for term in OUTBOUND_FORBIDDEN_TERMS if _matches_term(low, term)]