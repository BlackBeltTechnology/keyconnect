"""Join tokens (group-administration "Invite link tokens are secrets"): 256 bits from the CSPRNG, stored and looked
up only as the SHA-256 hex digest (an exact index lookup on the hash, no timing compare on the token)."""

import hashlib
import secrets


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def join_url(origin: str, token: str) -> str:
    """Always the configured web base URL, never the request's Host (\"Forged host\")."""
    return f"{origin}/join/{token}"
