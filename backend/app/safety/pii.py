"""PII hashing, text masking, and log filtering."""
import hashlib
import hmac
import logging
import re

_NON_DIGITS_RE = re.compile(r"\D+")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IN_MOBILE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
_LONG_NUMBER_RE = re.compile(r"(?<!\d)\d{7,}(?!\d)")
_PINCODE_RE = re.compile(r"(?<!\d)\d{6}(?!\d)")


def _normalize_phone_digits(phone: str) -> str:
    digits = _NON_DIGITS_RE.sub("", phone or "")
    return digits[-10:] if len(digits) > 10 else digits


def hash_phone(phone: str, salt: str) -> str:
    """Return HMAC-SHA256 hex digest of the last 10 digits of a phone number."""
    normalized = _normalize_phone_digits(phone)
    return hmac.new(salt.encode("utf-8"), normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def phone_last4(phone: str) -> str:
    """Return the last 4 digits of a phone number (safe for masked operator display)."""
    digits = _NON_DIGITS_RE.sub("", phone or "")
    return digits[-4:] if len(digits) >= 4 else digits


def mask_text(text: str, known_values: dict[str, str] | list[str] | None = None) -> str:
    """Replace known PII values and common PII regex patterns with safe tokens."""
    out = text or ""

    if isinstance(known_values, dict):
        pairs = sorted(
            ((token, val) for token, val in known_values.items() if val and len(val.strip()) >= 3),
            key=lambda kv: len(kv[1]),
            reverse=True,
        )
        for token, val in pairs:
            out = re.sub(re.escape(val.strip()), token, out, flags=re.IGNORECASE)
    elif known_values:
        for val in sorted((v for v in known_values if v and len(v.strip()) >= 3), key=len, reverse=True):
            out = re.sub(re.escape(val.strip()), "<PII>", out, flags=re.IGNORECASE)

    out = _EMAIL_RE.sub("<EMAIL>", out)
    out = _IN_MOBILE_RE.sub("<PHONE>", out)
    out = _LONG_NUMBER_RE.sub("<NUMBER>", out)
    out = _PINCODE_RE.sub("<PINCODE>", out)
    return out


class PiiMaskingFilter(logging.Filter):
    """Mask PII patterns from log records while preserving record.args shape (for uvicorn formatters)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str):
                record.msg = mask_text(record.msg)
            if isinstance(record.args, tuple):
                record.args = tuple(mask_text(a) if isinstance(a, str) else a for a in record.args)
            elif isinstance(record.args, dict):
                record.args = {k: (mask_text(v) if isinstance(v, str) else v) for k, v in record.args.items()}
        except Exception:
            pass
        return True