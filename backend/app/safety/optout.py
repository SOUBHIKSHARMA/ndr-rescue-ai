"""STOP / opt-out detection across EN, Hinglish, HI, TA, Bangla, and Telugu.

Note: phrases should be reviewed by native speakers before production launch.
"""
import re
import unicodedata

STOP_PHRASES: tuple[str, ...] = (
    # English / Hinglish
    "stop",
    "stop messages",
    "stop messaging",
    "stop please",
    "unsubscribe",
    "opt out",
    "optout",
    "band karo",
    "message mat bhejo",
    "mat bhejo",
    "msg mat bhejo",
    "bhejna band karo",
    "message band karo",
    "messages band karo",
    "msg band karo",
    # Hindi
    "बंद करो",
    "मैसेज मत भेजो",
    "मत भेजो",
    "भेजना बंद करो",
    "मैसेज बंद करो",
    # Tamil
    "நிறுத்து",
    "நிறுத்துங்கள்",
    "மெசேஜ் அனுப்பாதீர்கள்",
    # Bangla / Banglish
    "বন্ধ করো",
    "বন্ধ করুন",
    "মেসেজ পাঠাবেন না",
    "পাঠাবেন না",
    "bondho koro",
    "message pathaben na",
    # Telugu
    "ఆపండి",
    "ఆపు",
    "మెసేజ్ పంపకండి",
    "పంపకండి",
    "aapandi",
)

_WS_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    kept: list[str] = []
    for ch in (text or "").lower():
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "N", "M") or ch.isspace():
            kept.append(ch)
        else:
            kept.append(" ")
    return _WS_RE.sub(" ", "".join(kept)).strip()


def matched_stop_phrase(text: str) -> str | None:
    """Return the matched STOP phrase, or None if the message is not an opt-out request."""
    norm = _normalize(text)
    if not norm:
        return None
    words = norm.split()

    for phrase in STOP_PHRASES:
        if norm == phrase:
            return phrase
        if len(words) <= 4 and (" " in phrase or phrase in {"unsubscribe", "optout"}):
            if norm.startswith(phrase + " "):
                return phrase
        # "stop bhejna band karo", "please mat bhejo": short messages that end with a multi-word phrase
        if len(words) <= 5 and " " in phrase and norm.endswith(" " + phrase):
            return phrase
    return None


def is_stop(text: str) -> bool:
    return matched_stop_phrase(text) is not None