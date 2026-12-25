"""Protecting third-party TMS API keys (the eval API receives a key per conversation).

- tenant_ref_for_key: a stable, non-reversible label for a key (used for rate limiting and records).
- encrypt_secret / decrypt_secret: Fernet (AES + HMAC) with APP_ENCRYPTION_KEY, so keys are never stored in plain text.
"""
import hashlib

from cryptography.fernet import Fernet


def tenant_ref_for_key(api_key: str) -> str:
    return "k_" + hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


def encrypt_secret(plain: str, encryption_key: str) -> str:
    return Fernet(encryption_key.encode("utf-8")).encrypt(plain.encode("utf-8")).decode("utf-8")


def decrypt_secret(token: str, encryption_key: str) -> str:
    return Fernet(encryption_key.encode("utf-8")).decrypt(token.encode("utf-8")).decode("utf-8")


def generate_encryption_key() -> str:
    return Fernet.generate_key().decode("utf-8")