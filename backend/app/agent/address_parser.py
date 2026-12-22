"""Deterministic local address parser. Addresses are NEVER sent to an LLM."""
from dataclasses import dataclass
import re

from app.policy.rules import PINCODE_RE

_PIN6_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
_PIN5_RE = re.compile(r"(?<!\d)(\d{5})(?!\d)")
_LANDMARK_CUE_RE = re.compile(
    r"(?:(?:^|[\s,.;])(?:near|opposite|opp\.?|behind|next to|beside|in front of|"
    r"ke paas|ke saamne|ke peeche|के पास|के सामने|के पीछे|"
    r"அருகில்|எதிரில்|பின்னால்|"
    r"কাছে|সামনে|পিছনে|"
    r"जवळ|समोर|मागे|"
    r"దగ్గర|ఎదురుగా|వెనుక)\s+)"
    r"([^,.\n]+)",
    flags=re.IGNORECASE,
)
_FILLER_RE = re.compile(
    r"^\s*(?:my address is|mera address(?: hai)?|new address|updated address|address)\s*[:,-]?\s*",
    flags=re.IGNORECASE,
)
_HOUSE_CUE_RE = re.compile(
    r"(?:\d|house|flat|h\.?\s*no|#\s*\d|makan|plot|apt|apartment|मकान|வீடு|বাড়ি|घर|ఇల్లు)",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class AddressParts:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None
    bad_pincode: str | None = None


def parse_address(text: str) -> AddressParts:
    raw = (text or "").strip()
    if not raw:
        return AddressParts()

    pincode: str | None = None
    bad_pincode: str | None = None

    m6 = _PIN6_RE.search(raw)
    if m6 and PINCODE_RE.match(m6.group(1)):
        pincode = m6.group(1)
    else:
        m5 = _PIN5_RE.search(raw)
        if m5:
            bad_pincode = m5.group(1)

    landmark: str | None = None
    lm_match = _LANDMARK_CUE_RE.search(raw)
    if lm_match:
        lm_text = _PIN6_RE.sub("", lm_match.group(1))
        lm_text = _PIN5_RE.sub("", lm_text)
        lm_text = re.sub(r"\b(?:pin|pincode|pin code)\b\s*[:,-]?", "", lm_text, flags=re.IGNORECASE)
        lm_text = lm_text.strip(" ,.;:-")
        if lm_text:
            landmark = lm_text

    cleaned = raw
    if lm_match:
        cleaned = cleaned[: lm_match.start()] + " " + cleaned[lm_match.end() :]
    if pincode:
        cleaned = cleaned.replace(pincode, " ")
    if bad_pincode:
        cleaned = cleaned.replace(bad_pincode, " ")
    cleaned = re.sub(r"\b(?:pin|pincode|pin code)\b\s*[:,-]?", "", cleaned, flags=re.IGNORECASE)
    cleaned = _FILLER_RE.sub("", cleaned).strip(" ,.;:-")

    line1: str | None = None
    if cleaned and _HOUSE_CUE_RE.search(cleaned):
        line1 = re.sub(r"\s{2,}", " ", cleaned).strip(" ,.;:-")

    return AddressParts(line1=line1, landmark=landmark, pincode=pincode, bad_pincode=bad_pincode)