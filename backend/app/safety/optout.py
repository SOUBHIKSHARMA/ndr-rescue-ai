"""STOP / opt-out detection across EN, Hinglish, Hindi (Devanagari) and Tamil.

Note: phrases should be reviewed by native speakers before production launch.
"""
import re
import unicodedata

STOP_PHRASES: tuple[str, ...] = (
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
    "बंद करो",
    "मैसेज मत भेजो",
    "मत भेजो",
    "நிறுத்து",
    "நிறுத்துங்கள்",
    "மெசேஜ் அனுப்பாதீர்கள்",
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
    return None


def is_stop(text: str) -> bool:
    return matched_stop_phrase(text) is not None