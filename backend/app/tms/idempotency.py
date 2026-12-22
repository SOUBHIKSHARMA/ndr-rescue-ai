"""Stable idempotency keys so retries never double-book a TMS action."""
import hashlib
import json


def make_idempotency_key(ndr_id: str, action: str, payload: dict) -> str:
    """Return a deterministic key <= 128 chars for a given (ndr_id, action, payload)."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    act = action.strip().lower()
    prefix = f"ndr:{ndr_id}:{act}:"
    if len(prefix) + len(digest) <= 128:
        return f"{prefix}{digest}"
    trimmed_id = ndr_id[: max(1, 128 - len(f"ndr::{act}:{digest}"))]
    return f"ndr:{trimmed_id}:{act}:{digest}"