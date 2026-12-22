"""Lightweight language detection for EN, Hindi (Devanagari), Hinglish, and Tamil/Tanglish."""
import re

from app.models.enums import Language

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
_WORD_RE = re.compile(r"[a-z]+")

HINGLISH_MARKERS = {
    "hai", "nahi", "nahin", "kal", "parso", "aaj", "karo", "kar", "mera", "meri",
    "ghar", "haan", "ji", "chahiye", "kya", "bhai", "theek", "shaam", "subah",
    "dopahar", "bhej", "bhejo", "mat", "band", "ko", "mein", "dedo", "wapas",
}

TANGLISH_MARKERS = {
    "naalaikku", "naalai", "vendam", "illa", "illai", "seri", "sari", "veedu",
    "kaalai", "maalai", "madhiyam", "anuppu", "niruthu",
}


def opening_language(preferred_language: str | None) -> Language:
    val = (preferred_language or "").strip().lower()
    if val == "hi":
        return Language.HI
    if val == "ta":
        return Language.TA
    if val == "hinglish":
        return Language.HINGLISH
    return Language.EN


def detect_language(text: str, fallback: Language = Language.EN) -> Language:
    raw = (text or "").strip()
    if not raw:
        return fallback
    if _DEVANAGARI_RE.search(raw):
        return Language.HI
    if _TAMIL_RE.search(raw):
        return Language.TA

    words = set(_WORD_RE.findall(raw.lower()))
    if not words:
        return fallback
    if words & TANGLISH_MARKERS:
        return Language.TA
    if words & HINGLISH_MARKERS:
        return Language.HINGLISH
    return Language.EN