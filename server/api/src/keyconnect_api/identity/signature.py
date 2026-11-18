"""HMAC check for `/internal/keycloak-events` (identity): `X-KeyConnect-Signature: sha256=<hex>`."""

import hashlib
import hmac

HEADER = "X-KeyConnect-Signature"


def sign(secret: bytes, body: bytes) -> str:
    return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def verify(secret: bytes, body: bytes, header: str | None) -> bool:
    """Constant-time compare; a missing, empty or wrong signature is invalid."""
    if not secret or not header:
        return False
    return hmac.compare_digest(sign(secret, body).encode(), header.strip().encode())
