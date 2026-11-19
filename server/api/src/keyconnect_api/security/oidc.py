"""Keycloak OIDC for the BFF, the admin gate and the desktop bearer check.

Protocol and token checks are Authlib's: its framework-agnostic `OAuth2Client` generates state and PKCE (S256),
builds the authorize URL and the code, refresh and client-credentials requests (client_secret_post), and parses
token responses and OAuth errors; `CodeIDToken` checks ID tokens (iss, aud, azp, exp, iat, nonce, at_hash) and
joserfc (Authlib's JOSE library) verifies every JWS with RS256 only (never `none`). `_Client` only sends those
requests through our `httpx.AsyncClient`: Authlib's own httpx integration picks `httpx2` when installed (dev venv
only), so tests and the image would run different HTTP stacks. Authlib's Starlette integration is not used either:
it keeps sign-in state in a client-side session cookie, which the BFF's cookie rules forbid (`routes/web_auth.py`
keeps the login records in redis-kc).

The browser talks to the public issuer (`<origin>/auth/realms/<realm>`); keyconnect-api calls Keycloak on the
compose network (`KEYCLOAK_INTERNAL_URL`). Tokens carry the public issuer (`KC_HOSTNAME`), so no discovery
document is read: the endpoints are fixed here. The JWKS cache and its refetch throttle are ours (an unknown
`kid` refetches at most once per `JWKS_REFETCH_MIN_S`).
"""

import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
from authlib.common.errors import AuthlibBaseError
from authlib.common.security import generate_token
from authlib.oauth2.auth import ClientAuth
from authlib.oauth2.client import OAuth2Client
from authlib.oidc.core import CodeIDToken
from joserfc import jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import KeySet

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


class _Client(OAuth2Client):
    """Authlib's OAuth 2 client with its two HTTP hooks sent through `http` (an `httpx.AsyncClient`): `fetch_token`
    and `refresh_token` then return awaitables, as in Authlib's own async clients. One object per operation, so
    the token Authlib stores on it is never shared."""

    def __init__(self, http: httpx.AsyncClient, client_id: str, secret: str = ""):
        super().__init__(
            http,
            client_id=client_id,
            client_secret=secret or None,
            token_endpoint_auth_method="client_secret_post" if secret else "none",
            code_challenge_method="S256",
        )

    async def _send(self, url: str, body: str, headers: dict | None, auth: ClientAuth) -> dict[str, Any]:
        url, sent_headers, body = auth.prepare("POST", url, dict(headers or {}), body)
        resp = await self.session.post(url, content=body, headers=sent_headers)
        return dict(self.parse_response_token(resp))

    async def _fetch_token(self, url, body="", headers=None, auth=None, method="POST", **kwargs):  # type: ignore[override]
        return await self._send(url, body, headers, auth)

    async def _refresh_token(self, url, refresh_token=None, body="", headers=None, auth=None, **kwargs):  # type: ignore[override]
        return await self._send(url, body, headers, auth)  # no refresh token back: Tokens keeps the previous one


@dataclass(frozen=True)
class Authorization:
    """One sign-in's authorize redirect and the secrets the callback needs (kept server-side)."""

    url: str
    state: str
    nonce: str
    verifier: str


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
    def __init__(self, s: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.s = s
        self.issuer = f"{s.origin}/auth/realms/{s.keycloak_realm}"
        self.internal = f"{s.keycloak_url.rstrip('/')}/realms/{s.keycloak_realm}/protocol/openid-connect"
        self.http = httpx.AsyncClient(timeout=10, follow_redirects=False, transport=transport)
        self._jwks: dict[str, Any] = {}
        self._keys = KeySet([])
        self._jwks_at = 0.0

    # ---------------------------------------------------------------- browser-facing URLs (public issuer)
    def authorization(self, client_id: str, redirect_uri: str, **extra: str) -> Authorization:
        """Authorization Code + PKCE (S256) redirect with a fresh state and nonce (Authlib)."""
        nonce, verifier = generate_token(32), generate_token(64)
        url, state = _Client(self.http, client_id).create_authorization_url(
            f"{self.issuer}/protocol/openid-connect/auth",
            code_verifier=verifier,
            redirect_uri=redirect_uri,
            scope="openid",
            nonce=nonce,
            **extra,
        )
        return Authorization(url=url, state=state, nonce=nonce, verifier=verifier)

    def end_session_url(self, client_id: str, post_logout_redirect_uri: str) -> str:
        """RP-initiated logout without `id_token_hint` (no token in any URL)."""
        q = {"client_id": client_id, "post_logout_redirect_uri": post_logout_redirect_uri}
        return f"{self.issuer}/protocol/openid-connect/logout?{urlencode(q)}"

    # ---------------------------------------------------------------- back channel (compose network)
    async def _grant(self, client_id: str, secret: str, grant_type: str, **params: str) -> dict[str, Any]:
        client = _Client(self.http, client_id, secret)
        url = f"{self.internal}/token"
        try:
            if grant_type == "refresh_token":
                token = await client.refresh_token(url, refresh_token=params["refresh_token"])
            else:
                token = await client.fetch_token(url, grant_type=grant_type, **params)
        except AuthlibBaseError as e:  # an OAuth error body (`invalid_grant`, `unauthorized_client`, ...)
            raise GrantRejected(str(e.error)) from None
        except httpx.HTTPStatusError as e:  # error status without an OAuth error body
            if e.response.status_code in (400, 401):
                raise GrantRejected("invalid_grant") from None
            raise KeycloakUnavailable(f"token endpoint {e.response.status_code}") from None
        except (httpx.HTTPError, ValueError) as e:
            raise KeycloakUnavailable(type(e).__name__) from None
        if not token.get("access_token"):
            raise GrantRejected("no access token")
        return dict(token)

    async def redeem(
        self,
        client_id: str,
        secret: str,
        code: str,
        *,
        verifier: str,
        nonce: str,
        redirect_uri: str,
        max_age: int | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Code exchange with the PKCE verifier, then the ID-token checks; returns (ID-token claims, token body)."""
        body = await self._grant(
            client_id, secret, "authorization_code", code=code, code_verifier=verifier, redirect_uri=redirect_uri
        )
        claims = await self.id_token(
            body.get("id_token") or "", client_id, nonce=nonce, access_token=body["access_token"], max_age=max_age
        )
        return claims, body

    async def refresh(self, client_id: str, secret: str, refresh_token: str) -> dict:
        return await self._grant(client_id, secret, "refresh_token", refresh_token=refresh_token)

    async def client_credentials(self, client_id: str, secret: str) -> dict:
        return await self._grant(client_id, secret, "client_credentials")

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

    # ---------------------------------------------------------------- token checks
    async def _key_set(self, force: bool = False) -> KeySet:
        """Cached `JWKS_TTL_S`; an unknown `kid` (`force`) or an empty set refetches at most once per
        `JWKS_REFETCH_MIN_S`, so random `kid`s cannot turn into one Keycloak call each."""
        age = time.monotonic() - self._jwks_at
        stale = self._jwks_at == 0.0 or age > JWKS_TTL_S
        if stale or ((force or not self._jwks) and age >= JWKS_REFETCH_MIN_S):
            try:
                r = await self.http.get(f"{self.internal}/certs")
                r.raise_for_status()
                keys = {k["kid"]: k for k in r.json().get("keys", []) if k.get("use", "sig") == "sig" and "kid" in k}
                jwks = {"keys": list(keys.values())}
                self._keys = KeySet.import_key_set(jwks) if keys else KeySet([])  # type: ignore[arg-type]
            except (httpx.HTTPError, ValueError, JoseError) as e:
                raise KeycloakUnavailable(type(e).__name__) from e
            self._jwks = keys
            self._jwks_at = time.monotonic()
        return self._keys

    async def _decode(self, token: str) -> jwt.Token:
        """A realm-signed RS256 JWS (joserfc); claims are not checked here."""
        try:
            try:
                return jwt.decode(token, await self._key_set(), algorithms=ALGORITHMS)
            except InvalidKeyIdError:
                return jwt.decode(token, await self._key_set(force=True), algorithms=ALGORITHMS)
        except (JoseError, ValueError, TypeError, KeyError) as e:
            raise TokenInvalid(type(e).__name__) from e

    async def id_token(
        self, token: str, client_id: str, *, nonce: str, access_token: str, max_age: int | None = None
    ) -> dict[str, Any]:
        """Authlib `CodeIDToken` checks: issuer, `aud` contains the client, `azp`, real-time `exp`, `iat` not in
        the future, `nonce`, `at_hash` of the access token, `auth_time` when `max_age` was asked."""
        decoded = await self._decode(token)
        claims = CodeIDToken(
            decoded.claims,
            decoded.header,
            {
                "iss": {"essential": True, "value": self.issuer},
                "aud": {"essential": True, "values": [client_id]},
                "sub": {"essential": True},
            },
            {"nonce": nonce, "client_id": client_id, "access_token": access_token, "max_age": max_age},
        )
        try:
            claims.validate()
        except (JoseError, ValueError, TypeError) as e:
            raise TokenInvalid(type(e).__name__) from e
        return dict(claims)

    async def verify(self, token: str, *, azp: str | None = None, check_exp: bool = True) -> dict[str, Any]:
        """Claims of a realm-signed JWT (desktop access token, logout token), or TokenInvalid. Expiry is
        Keycloak's: real time, never the test clock. `check_exp=False` (logout tokens) skips `exp` only."""
        claims = dict((await self._decode(token)).claims)
        options: dict[str, Any] = {"iss": {"essential": True, "value": self.issuer}}
        if check_exp:
            options |= {"sub": {"essential": True}, "exp": {"essential": True}}
        try:
            jwt.JWTClaimsRegistry(**options).validate(
                claims if check_exp else {k: v for k, v in claims.items() if k != "exp"}
            )
        except (JoseError, ValueError, TypeError) as e:
            raise TokenInvalid(type(e).__name__) from e
        if azp is not None and claims.get("azp") != azp:
            raise TokenInvalid("client")
        return claims
