"""Keycloak OIDC for the BFF, the admin gate and the desktop bearer check.

The browser talks to the public issuer (`<origin>/auth/realms/<realm>`); keyconnect-api calls Keycloak on the
compose network (`KEYCLOAK_INTERNAL_URL`). Tokens carry the public issuer (`KC_HOSTNAME`). JWT checks pin the
algorithm to RS256 (never `none`), the issuer and the realm's JWKS; an unknown `kid` refetches the JWKS once.
"""

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from ..settings import Settings

ALGORITHMS = ["RS256"]
JWKS_TTL_S = 300
JWKS_REFETCH_MIN_S = 30.0


class TokenInvalid(Exception):
    """Signature, issuer, audience, expiry or client of a token is wrong."""


class GrantRejected(Exception):
    """Keycloak refused the code or refresh token (`invalid_grant`): the session is over."""


class KeycloakUnavailable(Exception):
    """Keycloak did not answer usefully (network, 5xx)."""


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str | None
    id_token: str | None
    expires_at: float  # access token, epoch seconds (KeyConnect clock)
    refresh_expires_at: float | None

    @classmethod
    def from_response(cls, body: dict[str, Any], now: float, previous: "Tokens | None" = None) -> "Tokens":
        refresh_in = body.get("refresh_expires_in")
        return cls(
            access_token=body["access_token"],
            refresh_token=body.get("refresh_token") or (previous.refresh_token if previous else None),
            id_token=body.get("id_token") or (previous.id_token if previous else None),
            expires_at=now + float(body.get("expires_in", 300)),
            refresh_expires_at=now + float(refresh_in) if refresh_in else None,
        )


class OIDC:
    def __init__(self, s: Settings, http: httpx.AsyncClient | None = None):
        self.s = s
        self.issuer = f"{s.origin}/auth/realms/{s.keycloak_realm}"
        self.internal = f"{s.keycloak_url.rstrip('/')}/realms/{s.keycloak_realm}/protocol/openid-connect"
        self.http = http or httpx.AsyncClient(timeout=10, follow_redirects=False)
        self._jwks: dict[str, Any] = {}
        self._jwks_at = 0.0

    # ---------------------------------------------------------------- browser-facing URLs (public issuer)
    def authorize_url(
        self, client_id: str, redirect_uri: str, state: str, nonce: str, challenge: str, **extra: str
    ) -> str:
        q = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            **extra,
        }
        return f"{self.issuer}/protocol/openid-connect/auth?{urlencode(q)}"

    def end_session_url(self, client_id: str, post_logout_redirect_uri: str) -> str:
        """RP-initiated logout without `id_token_hint` (no token in any URL)."""
        q = {"client_id": client_id, "post_logout_redirect_uri": post_logout_redirect_uri}
        return f"{self.issuer}/protocol/openid-connect/logout?{urlencode(q)}"

    # ---------------------------------------------------------------- back channel (compose network)
    async def token(self, data: dict[str, str]) -> dict[str, Any]:
        try:
            r = await self.http.post(f"{self.internal}/token", data=data)
        except httpx.HTTPError as e:
            raise KeycloakUnavailable(type(e).__name__) from e
        if r.status_code in (400, 401):
            raise GrantRejected(r.json().get("error", "invalid_grant") if r.content else "invalid_grant")
        if r.status_code != 200:
            raise KeycloakUnavailable(f"token endpoint {r.status_code}")
        return dict(r.json())

    async def exchange(self, client_id: str, secret: str, code: str, verifier: str, redirect_uri: str) -> dict:
        return await self.token(
            {
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": secret,
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
            }
        )

    async def refresh(self, client_id: str, secret: str, refresh_token: str) -> dict:
        return await self.token(
            {
                "grant_type": "refresh_token",
                "client_id": client_id,
                "client_secret": secret,
                "refresh_token": refresh_token,
            }
        )

    async def logout(self, client_id: str, secret: str, refresh_token: str) -> None:
        """Ends the Keycloak user session the refresh token belongs to (not the desktop offline session)."""
        try:
            await self.http.post(
                f"{self.internal}/logout",
                data={
                    "client_id": client_id,
                    "client_secret": secret,
                    "refresh_token": refresh_token,
                },
            )
        except httpx.HTTPError as e:
            raise KeycloakUnavailable(type(e).__name__) from e

    async def _jwk_set(self, force: bool = False) -> dict[str, Any]:
        """Cached `JWKS_TTL_S`; an unknown `kid` (`force`) or an empty set refetches at most once per
        `JWKS_REFETCH_MIN_S`, so random `kid`s cannot turn into one Keycloak call each."""
        age = time.monotonic() - self._jwks_at
        stale = self._jwks_at == 0.0 or age > JWKS_TTL_S
        if stale or ((force or not self._jwks) and age >= JWKS_REFETCH_MIN_S):
            try:
                r = await self.http.get(f"{self.internal}/certs")
                r.raise_for_status()
            except httpx.HTTPError as e:
                raise KeycloakUnavailable(type(e).__name__) from e
            self._jwks = {k["kid"]: k for k in r.json().get("keys", []) if k.get("use", "sig") == "sig"}
            self._jwks_at = time.monotonic()
        return self._jwks

    async def _key(self, token: str) -> Any:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as e:
            raise TokenInvalid("malformed") from e
        if header.get("alg") not in ALGORITHMS:
            raise TokenInvalid("algorithm")
        kid = header.get("kid")
        keys = await self._jwk_set()
        if kid not in keys:
            keys = await self._jwk_set(force=True)
        if kid not in keys:
            raise TokenInvalid("unknown key")
        return jwt.PyJWK(keys[kid]).key

    async def verify(
        self,
        token: str,
        *,
        audience: str | None = None,
        azp: str | None = None,
        nonce: str | None = None,
        check_exp: bool = True,
    ) -> dict[str, Any]:
        """Claims of a realm-signed JWT, or TokenInvalid. Expiry is Keycloak's: real time, never the test clock."""
        key = await self._key(token)
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=ALGORITHMS,
                issuer=self.issuer,
                audience=audience,
                options={
                    "verify_aud": audience is not None,
                    "verify_exp": False,
                    "verify_iat": False,
                    "verify_nbf": False,
                    "require": ["iss", "sub"] if check_exp else ["iss"],
                },
            )
        except jwt.PyJWTError as e:
            raise TokenInvalid(type(e).__name__) from e
        if check_exp and float(claims.get("exp", 0)) <= time.time():
            raise TokenInvalid("expired")
        if azp is not None and claims.get("azp") != azp:
            raise TokenInvalid("client")
        if nonce is not None and claims.get("nonce") != nonce:
            raise TokenInvalid("nonce")
        return dict(claims)
