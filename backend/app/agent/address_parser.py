"""Deterministic local address parser. Addresses are NEVER sent to an LLM."""
from dataclasses import dataclass
import re

from app.policy.rules import PINCODE_RE

_PIN6_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
_PIN5_RE = re.compile(r"(?<!\d)(\d{5})(?!\d)")
# "near X" style cues come BEFORE the landmark (English) ...
_PREFIX_CUE_RE = re.compile(
    r"(?:^|\s)(near|opposite|opp\.?|behind|next to|beside|in front of|close to|landmark\s*(?:is)?\s*[:\-]?)\s*(.+)$",
    flags=re.IGNORECASE,
)
# ... while Indian languages put them AFTER it: "Shiv Mandir ke paas", "கோயில் அருகில்", "মন্দিরের কাছে".
_POSTFIX_CUE_RE = re.compile(
    r"^(.+?)\s*(ke paas|ke pass|ke saamne|ke samne|ke peeche|ke piche|ke bagal mein|"
    r"के पास|के सामने|के पीछे|के बगल में|"
    r"அருகில்|அருகே|எதிரில்|எதிரே|பின்னால்|பக்கத்தில்|கிட்ட|"
    r"কাছে|সামনে|পিছনে|পাশে|"
    r"దగ్గర|ఎదురుగా|వెనుక|పక్కన)\s*$",
    flags=re.IGNORECASE,
)
_CHUNK_SPLIT_RE = re.compile(r"[,;\n]+|\.\s+|\s+-\s+|।")
# Complaint chatter ("House no is missing", "Ghar ka number missing tha") is not part of the address.
_COMPLAINT_RE = re.compile(
    r"\b(?:missing|wrong|incorrect|galat|nahi mila|not found|couldn't find)\b|गलत|தவறு", flags=re.IGNORECASE
)
_PIN_WORD_RE = re.compile(r"\b(?:pin|pincode|pin code|पिन|पिनकोड)\b\s*[:,-]?", flags=re.IGNORECASE)
_FILLER_RE = re.compile(
    r"^\s*(?:my address is|mera address(?: hai)?|new address|updated address|full address|complete address|"
    r"correct address|poora address|pura address|naya address|address)\s*(?:is|hai)?\s*[:,-]?\s*",
    flags=re.IGNORECASE,
)
_HOUSE_CUE_RE = re.compile(
    r"(?:\d|house|flat|h\.?\s*no|#\s*\d|makan|plot|apt|apartment|मकान|வீடு|বাড়ি|ఇల్లు)",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class AddressParts:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None
    bad_pincode: str | None = None


def _strip_pins(text: str) -> str:
    return _PIN_WORD_RE.sub(" ", _PIN5_RE.sub(" ", _PIN6_RE.sub(" ", text))).strip(" ,.;:-")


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

    # Work chunk by chunk ("12 MG Road, near City Mall, 560034"): one chunk is the landmark,
    # the house/street chunks before it form line 1, and chatter like "Address galat hai" is dropped.
    chunks = [c.strip() for c in _CHUNK_SPLIT_RE.split(raw) if c and c.strip()]
    landmark: str | None = None
    landmark_index: int | None = None
    line_chunks: list[tuple[int, str]] = []
    for index, chunk in enumerate(chunks):
        if landmark is None:
            prefix = _PREFIX_CUE_RE.search(chunk)
            postfix = _POSTFIX_CUE_RE.match(chunk) if prefix is None else None
            if prefix or postfix:
                found = _strip_pins(prefix.group(2) if prefix else postfix.group(1))
                before = _strip_pins(chunk[: prefix.start()]) if prefix else ""
                if found:
                    landmark, landmark_index = found, index
                    if before and _HOUSE_CUE_RE.search(before):
                        line_chunks.append((index, _FILLER_RE.sub("", before).strip(" ,.;:-")))
                    continue
        cleaned = _FILLER_RE.sub("", _strip_pins(chunk)).strip(" ,.;:-")
        if _COMPLAINT_RE.search(cleaned) and not re.search(r"\d", cleaned):
            continue
        if cleaned and re.search(r"\w", cleaned):
            line_chunks.append((index, cleaned))

    line1: str | None = None
    start = next((i for i, (_, c) in enumerate(line_chunks) if _HOUSE_CUE_RE.search(c)), None)
    if start is not None:
        picked = [line_chunks[start][1]]
        last_index = line_chunks[start][0]
        for chunk_index, chunk in line_chunks[start + 1:]:
            if chunk_index != last_index + 1 or (landmark_index is not None and chunk_index > landmark_index):
                break  # stop at a gap (e.g. the landmark) or once past the landmark
            picked.append(chunk)
            last_index = chunk_index
        line1 = re.sub(r"\s{2,}", " ", ", ".join(picked)).strip(" ,.;:-") or None

    return AddressParts(line1=line1, landmark=landmark, pincode=pincode, bad_pincode=bad_pincode)
