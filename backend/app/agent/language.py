"""Language detection for EN, HI, Hinglish, TA, Bangla (BN), Marathi (MR), and Telugu (TE)."""
import re

from app.models.enums import Language

_BENGALI_RE = re.compile(r"[\u0980-\u09FF]")
_TELUGU_RE = re.compile(r"[\u0C00-\u0C7F]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
_WORD_RE = re.compile(r"[a-z]+")

MARATHI_DEVANAGARI_MARKERS = (
    "उद्या", "परवा", "आज", "सकाळी", "दुपारी", "संध्याकाळी", "नको", "आहे", "कृपया",
    "थांबवा", "बंद करा", "परत", "पत्ता", "घर", "ऑनलाईन", "रविवारी",
)
MARATHI_UNIQUE_MARKERS = (
    "उद्या", "परवा", "सकाळी", "दुपारी", "संध्याकाळी", "नको", "आहे", "थांबवा",
    "रविवारी", "पत्ता", "ऑनलाईन", "पाठवा", "पाठवू नका", "केली नाही", "केली", "हवी",
    "पाहिजे", "मला", "माझा", "माझी", "आम्ही", "झाला", "झाली",
)

HINGLISH_MARKERS = {
    "hai", "nahi", "nahin", "kal", "parso", "aaj", "karo", "kar", "mera", "meri",
    "ghar", "haan", "ji", "chahiye", "kya", "bhai", "theek", "shaam", "subah",
    "dopahar", "bhej", "bhejo", "mat", "band", "ko", "mein", "dedo", "wapas",
}

TANGLISH_MARKERS = {
    "naalaikku", "naalai", "vendam", "illa", "illai", "seri", "sari", "veedu",
    "kaalai", "maalai", "madhiyam", "anuppu", "niruthu",
}

BANGLISH_MARKERS = {
    "aajke", "kaal", "agaamikaal", "porshu", "sokaal", "dupur", "bikel", "sondhya",
    "bhalo", "lagbe", "pathao", "pathaben", "bondho", "ferot", "bari", "thikana",
}

ROMAN_MARATHI_MARKERS = {
    "udya", "parva", "sakaali", "dupari", "sandhyakali", "nako", "aahe", "thambva",
    "pathva", "patta", "mazha", "mala", "havi",
}

ROMAN_TELUGU_MARKERS = {
    "repu", "ellundi", "eroju", "vaddhu", "vaddu", "kaavali", "madhyahnam",
    "saayantram", "pampandi", "aapandi", "illu", "chirunama",
}


def opening_language(preferred_language: str | None) -> Language:
    val = (preferred_language or "").strip().lower()
    mapping = {
        "hi": Language.HI,
        "ta": Language.TA,
        "hinglish": Language.HINGLISH,
        "bn": Language.BN,
        "mr": Language.MR,
        "te": Language.TE,
    }
    return mapping.get(val, Language.EN)


def detect_language(text: str, fallback: Language = Language.EN) -> Language:
    raw = (text or "").strip()
    if not raw:
        return fallback
    if _BENGALI_RE.search(raw):
        return Language.BN
    if _TELUGU_RE.search(raw):
        return Language.TE
    if _TAMIL_RE.search(raw):
        return Language.TA
    if _DEVANAGARI_RE.search(raw):
        if any(m in raw for m in MARATHI_UNIQUE_MARKERS):
            return Language.MR
        return Language.HI

    words = set(_WORD_RE.findall(raw.lower()))
    if not words:
        return fallback
    if words & ROMAN_TELUGU_MARKERS:
        return Language.TE
    if words & TANGLISH_MARKERS:
        return Language.TA
    if words & BANGLISH_MARKERS:
        return Language.BN
    if words & ROMAN_MARATHI_MARKERS:
        return Language.MR
    if words & HINGLISH_MARKERS:
        return Language.HINGLISH
    return Language.EN