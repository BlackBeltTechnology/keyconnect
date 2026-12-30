"""Plugin authentication (admin-plugin "Plugin requests are authenticated by gate, claim and membership", D8).

1. The frame posts LiteLLM's identity claim to `/kc-plugin/api/plugin-auth`. It is accepted when it decrypts with
   `KC_PLUGIN_AUTH_KEY` (= urlsafe_b64(HMAC-SHA256(LITELLM_SALT_KEY, "keyconnect")); keyconnect-api never holds the
   salt), names plugin `keyconnect`, is unexpired, names the gate session's user, and that user holds
   `keyconnect-admin` in KeyConnect's records (the claim's role is never trusted).
2. Success issues a plugin session: an opaque token in a host-only `HttpOnly`, `SameSite=Strict`, `Path=/kc-plugin/`
   cookie, stored hashed in redis-kc, bound to the gate session and living no longer than it. The CSRF token is an
   HMAC of the gate session, returned in the body (the frame keeps it in memory only): a second tab replaces the
   plugin cookie, but both tabs' tokens stay valid; another sign-in or person has another one.
3. Every page API needs the gate session, the plugin session (same gate), the role re-read from the records; writes
   need `X-CSRF-Token` and count against the plugin write limit (60 per admin per minute).
"""

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from typing import Annotated

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Request
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from .. import auth
from ..db.models import User
from ..errors import Code, KeyConnectError, forbidden, unauthenticated, unavailable
from ..security import gate, ratelimit, runtime, sessions

PLUGIN = "keyconnect"
COOKIE = "kc-plugin"
COOKIE_PATH = "/kc-plugin/"
_KEY = "kc:api:pluginsess:{}"


class ClaimRefused(Exception):
    pass


def derive_key(salt: str, plugin: str = PLUGIN) -> str:
    """The Fernet key LiteLLM uses for `plugin`'s claim; computed at deploy (ops), never at runtime."""
    return base64.urlsafe_b64encode(hmac.new(salt.encode(), plugin.encode(), hashlib.sha256).digest()).decode()


def verify_claim(token: str, key: str, now: float) -> str:
    """The claim's `user_id`, or ClaimRefused (does not decrypt, other plugin, expired, no user)."""
    try:
        claim = json.loads(Fernet(key.encode()).decrypt(token.encode()))
    except (InvalidToken, ValueError, TypeError):
        raise ClaimRefused("claim does not decrypt") from None
    if not isinstance(claim, dict) or claim.get("plugin") != PLUGIN:
        raise ClaimRefused("claim for another plugin")
    try:
        if float(claim.get("exp", 0)) <= now:
            raise ClaimRefused("claim expired")
    except (TypeError, ValueError):
        raise ClaimRefused("claim expiry unreadable") from None
    user = claim.get("user_id")
    if not isinstance(user, str) or not user:
        raise ClaimRefused("claim names no user")
    return user


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_for(rt: runtime.Runtime, gate_id: str) -> str:
    mac = hmac.new(rt.settings.require("session_secret").encode(), f"plugin-csrf:{gate_id}".encode(), hashlib.sha256)
    return base64.urlsafe_b64encode(mac.digest()).rstrip(b"=").decode()


@dataclass(frozen=True)
class PluginAdmin:
    """A realm admin calling a plugin page API."""

    principal: auth.Principal
    name: str
    gate_id: str
    auth_time: float | None  # the gate sign-in's Keycloak `auth_time` (fresh sign-in checks, 8.10)

    @property
    def user_id(self) -> str:
        return self.principal.user_id


def admin_host(request: Request) -> str:
    host = gate.request_admin_host(runtime.get().settings, request)
    if host is None:  # the edge answers 404 elsewhere; keyconnect-api does too
        raise KeyConnectError(404, Code.NOT_FOUND, "Not found")
    return host


async def _gate(request: Request, host: str, db):  # type: ignore[no-untyped-def]
    sid = request.cookies.get(sessions.GATE_COOKIE)
    row = await sessions.load(runtime.get(), db, sid, "gate", host) if sid else None
    if row is None:
        raise unauthenticated("Sign in to the admin site again")
    return row


async def exchange(request: Request, session_claim: str) -> tuple[str, str, str, int, str]:
    """Claim -> (user_id, name, plugin session token, max age s, CSRF token). Raises 401/403."""
    rt = runtime.get()
    host = admin_host(request)
    try:
        async with rt.db() as db:
            row = await _gate(request, host, db)
            try:
                user = verify_claim(session_claim, rt.settings.require("plugin_auth_key"), await rt.now())
            except ClaimRefused:
                raise unauthenticated("LiteLLM's sign-in could not be checked, reload the page") from None
            if user != row.user_id:
                raise unauthenticated("LiteLLM's sign-in is for another person")
            who = await auth.resolve(row.user_id, "gate", row.id_hash, db)
            if not who.is_admin:
                raise forbidden("The KeyConnect plugin is for KeyConnect admins only")
            u = await db.get(User, who.user_id)
            name = u.display_name if u else who.user_id
            ttl = int(min(row.absolute_expires_at.timestamp(), row.idle_expires_at.timestamp()) - await rt.now())
            if ttl <= 0:
                raise unauthenticated("Sign in to the admin site again")
            token = secrets.token_urlsafe(32)
            await rt.redis.set(_KEY.format(_hash(token)), json.dumps({"u": who.user_id, "g": row.id_hash}), ex=ttl)
    except (SQLAlchemyError, RedisError, OSError):
        raise unavailable() from None
    return who.user_id, name, token, ttl, csrf_for(rt, row.id_hash)


async def plugin_admin(request: Request) -> PluginAdmin:
    """Page API reads: gate session + plugin session (bound to it) + `keyconnect-admin` from the records."""
    rt = runtime.get()
    host = admin_host(request)
    token = request.cookies.get(COOKIE)
    try:
        async with rt.db() as db:
            row = await _gate(request, host, db)
            raw = await rt.redis.get(_KEY.format(_hash(token))) if token else None
            data = json.loads(raw) if raw else None
            if not data or data.get("g") != row.id_hash or data.get("u") != row.user_id:
                raise unauthenticated("Open the KeyConnect workspace from LiteLLM again")
            who = await auth.resolve(row.user_id, "gate", row.id_hash, db)
            if not who.is_admin:
                raise forbidden("The KeyConnect plugin is for KeyConnect admins only")
            u = await db.get(User, who.user_id)
            auth_time = row.auth_time.timestamp() if row.auth_time else None
            return PluginAdmin(who, u.display_name if u else who.user_id, row.id_hash, auth_time)
    except (SQLAlchemyError, RedisError, OSError):
        raise unavailable() from None


async def plugin_writer(request: Request, who: Annotated[PluginAdmin, Depends(plugin_admin)]) -> PluginAdmin:
    """Page API writes: `plugin_admin` + CSRF + 60 writes per admin per minute."""
    sent = request.headers.get("X-CSRF-Token") or ""
    if not sent or not hmac.compare_digest(csrf_for(runtime.get(), who.gate_id), sent):
        raise KeyConnectError(403, Code.CSRF, "This page is out of date, please reload it")
    await ratelimit.hit(runtime.get(), "plugin", who.user_id)
    return who


Admin = Annotated[PluginAdmin, Depends(plugin_admin)]
Writer = Annotated[PluginAdmin, Depends(plugin_writer)]
