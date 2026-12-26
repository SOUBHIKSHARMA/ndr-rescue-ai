"""Signed console session tokens (HMAC-SHA256, standard library only).

Token = base64url(JSON payload) + "." + base64url(HMAC of that text). The payload holds only the
operator id and an expiry time; it is signed, not encrypted, so it never contains anything secret.
"""
import base64
import hashlib
import hmac
import json
import time


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str, secret: str) -> str:
    return _b64(hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())


def issue_token(operator_id: str, secret: str, ttl_seconds: int, now: float | None = None) -> str:
    issued = int(now if now is not None else time.time())
    body = _b64(json.dumps({"sub": operator_id, "exp": issued + ttl_seconds}, separators=(",", ":")).encode())
    return f"{body}.{_sign(body, secret)}"


def read_token(token: str, secret: str, now: float | None = None) -> str | None:
    """Return the operator id if the token is genuine and not expired, else None."""
    try:
        body, signature = token.split(".", 1)
        if not hmac.compare_digest(signature, _sign(body, secret)):
            return None
        payload = json.loads(_unb64(body))
        if int(payload["exp"]) < int(now if now is not None else time.time()):
            return None
        return str(payload["sub"])
    except (ValueError, KeyError, TypeError):
        return None