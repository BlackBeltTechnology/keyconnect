"""AES-256-GCM blobs for provider tokens, PKCE verifiers and device codes (architecture 4.1).

Blob = nonce (12) || ciphertext || tag (16); `key_id` names the key in `KEYCONNECT_ENCRYPTION_KEY`
(`<key_id>:<base64 32 bytes>`) or `KEYCONNECT_ENCRYPTION_KEYS_OLD` (comma list, decrypt only).
"""

import base64
import json
import os
from dataclasses import dataclass
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .. import settings as settings_mod


def _parse(spec: str) -> tuple[str, bytes]:
    key_id, _, b64 = spec.strip().partition(":")
    key = base64.b64decode(b64)
    if not key_id or len(key) != 32:
        raise ValueError("encryption key must be `<key_id>:<base64 of 32 bytes>`")
    return key_id, key


@dataclass(frozen=True)
class KeyRing:
    current_id: str
    keys: dict[str, bytes]

    @classmethod
    def from_settings(cls, s: settings_mod.Settings | None = None) -> "KeyRing":
        s = s or settings_mod.load()
        cur_id, cur = _parse(s.require("encryption_key"))
        keys = {cur_id: cur}
        for spec in (s.encryption_keys_old or "").split(","):
            if spec.strip():
                kid, k = _parse(spec)
                keys.setdefault(kid, k)
        return cls(cur_id, keys)

    def seal(self, plaintext: bytes) -> tuple[bytes, str]:
        nonce = os.urandom(12)
        return nonce + AESGCM(self.keys[self.current_id]).encrypt(nonce, plaintext, None), self.current_id

    def open(self, blob: bytes, key_id: str) -> bytes:
        return AESGCM(self.keys[key_id]).decrypt(blob[:12], blob[12:], None)

    def seal_json(self, value: dict[str, Any]) -> tuple[bytes, str]:
        return self.seal(json.dumps(value, separators=(",", ":")).encode())

    def open_json(self, blob: bytes, key_id: str) -> dict[str, Any]:
        return json.loads(self.open(blob, key_id))


def new_key_spec(key_id: str = "k1") -> str:
    """A fresh `<key_id>:<base64>` value (dev-env and tests)."""
    return f"{key_id}:{base64.b64encode(os.urandom(32)).decode()}"
