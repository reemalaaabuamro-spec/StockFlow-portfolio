"""Webhook signature, shared with the fake provider (no database imports here)."""

import hashlib
import hmac


def sign(key: str, timestamp: str, body: bytes) -> str:
    return hmac.new(key.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def is_signature_valid(key: str, timestamp: str, signature: str, body: bytes) -> bool:
    return hmac.compare_digest(sign(key, timestamp, body).encode(), signature.encode())  # constant time
