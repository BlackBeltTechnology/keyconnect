"""OIDC sign-in class (`/api/web/auth/*`, login-transaction cookie `__Host-kc-login`) and the Keycloak
back-channel logout (logout-token class). WP-websec.

Sign-in is Authorization Code + PKCE run by this backend-for-frontend; the protocol (state, nonce, PKCE, code
exchange, ID-token checks) is Authlib's (`security/oidc.py`). Each sign-in's record (state, nonce, PKCE verifier,
return path) lives 10 minutes in redis-kc under `{binding}.{state}` and is used once; `__Host-kc-login`
(SameSite=Lax) holds only the browser binding, so several tabs sign in at once. The callback clears the cookie
when no other sign-in of the browser is pending. Every start counts toward the per-IP `signin` limit and the
deployment-wide `logins` cap (redis-kc runs `noeviction` for the ledger, so these records are bounded by count,
not by maxmemory).
Tokens stay on the server; the browser gets only the `__Host-kc-session` cookie (SameSite=Strict).

The admin-gate login (`/api/web/auth/gate/*`, client `kc-gate`) is served on the admin hosts too: Caddy
routes it to keyconnect-api before `forward_auth`, and its cookie is scoped to the admin host.
"""

import hmac
import re
import secrets
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import RedirectResponse
from keyconnect_plugin.ledger import keys
from pydantic import BaseModel
from redis.exceptions import RedisError

from .. import auth
from ..auth import web_csrf
from ..db.models import User, WebSession
from ..errors import ERROR_RESPONSES, Code, KeyConnectError, forbidden, unauthenticated, unavailable
from ..identity import service as identity_service
from ..security import gate, ratelimit, runtime, second_check, sessions
from ..security.oidc import GrantRejected, KeycloakUnavailable, TokenInvalid, Tokens

router = APIRouter(tags=["web-auth"], responses=ERROR_RESPONSES)

LOGIN_TTL_S = 600
GATE_HINT_COOKIE = "__Host-kc-gate-who"  # which admin last signed in to the gate here (signed): picks the acr level
BINDING_RE = re.compile(r"[A-Za-z0-9_-]{32}")  # secrets.token_urlsafe(24): only ids we issued key a record


class LoginExpired(KeyConnectError):
    """No usable login transaction at the callback (cookie lost or blocked, expired, replayed, foreign state)."""

    def __init__(self) -> None:
        super().__init__(401, Code.UNAUTHENTICATED, "Sign-in expired, please try again")


BACKCHANNEL_EVENT = "http://schemas.openid.net/event/backchannel-logout"


class LogoutResult(BaseModel):
    end_session_url: str  # Keycloak RP-initiated logout; the browser navigates there


def safe_return(path: str | None, default: str = "/metrics") -> str:
    """Only same-site absolute paths (no scheme, no `//host`, no backslash tricks)."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path or any(c < " " for c in path):
        return default
    return path


def set_cookie(resp: Response, name: str, value: str, max_age: int, samesite: str) -> None:
    resp.set_cookie(name, value, max_age=max_age, path="/", secure=True, httponly=True, samesite=samesite)  # type: ignore[arg-type]


def clear_cookie(resp: Response, name: str, samesite: str) -> None:
    resp.delete_cookie(name, path="/", secure=True, httponly=True, samesite=samesite)  # type: ignore[arg-type]


def _txn_key(binding: str, state: str) -> str:
    """One record per sign-in (state), bound to the browser's login cookie: tabs never replace each other's."""
    return keys.api_login_txn(txn_id=f"{binding}.{state}")


@dataclass(frozen=True)
class Finished:
    claims: dict
    tokens: Tokens
    txn: dict[str, str]
    pending: int  # other sign-ins of this browser still pending (0: the login cookie can go)


def finish_cookies(resp: Response, done: Finished) -> None:
    if not done.pending:
        clear_cookie(resp, sessions.LOGIN_COOKIE, "lax")


async def start_login(
    request: Request,
    kind: str,
    client_id: str,
    redirect_uri: str,
    return_to: str,
    host: str = "",
    step: str = "",
    who: str = "",
    **extra: str,
) -> RedirectResponse:
    """`who`: the person this sign-in is for, if known; the callback never signs in somebody else silently."""
    rt = runtime.get()
    await ratelimit.hit(rt, "logins", "all")  # bounds the login records in redis-kc (the ledger's instance)
    binding = request.cookies.get(sessions.LOGIN_COOKIE) or ""
    if not BINDING_RE.fullmatch(binding):  # absent or not one we issued: a new browser binding
        binding = secrets.token_urlsafe(24)
    auth = rt.oidc.authorization(client_id, redirect_uri, **extra)
    key, pending = _txn_key(binding, auth.state), keys.api_login_binding(binding=binding)
    created = str(await rt.now())
    try:
        async with rt.redis.pipeline(transaction=True) as pipe:
            pipe.hset(
                key,
                mapping={
                    "kind": kind,
                    "state": auth.state,
                    "nonce": auth.nonce,
                    "verifier": auth.verifier,
                    "return_to": return_to,
                    "host": host,
                    "step": step,  # "1": the gate's second-factor step-up (a second miss is refused)
                    "who": who,
                    "created": created,
                    "wall": str(time.time()),  # real time, as Keycloak's auth_time (passkey offer)
                },
            )
            pipe.expire(key, LOGIN_TTL_S)
            pipe.sadd(pending, auth.state)
            pipe.expire(pending, LOGIN_TTL_S)
            await pipe.execute()
    except RedisError:
        raise unavailable() from None
    resp = RedirectResponse(auth.url, 302)
    set_cookie(resp, sessions.LOGIN_COOKIE, binding, LOGIN_TTL_S, "lax")
    return resp


async def finish_login(
    request: Request,
    kind: str,
    client_id: str,
    secret_name: str,
    redirect_uri: str,
    state: str,
    code: str | None,
    error: str | None,
    max_age: int | None = None,
) -> Finished:
    """Checks and consumes the login record, redeems the code (Authlib: PKCE verifier, ID-token checks)."""
    rt = runtime.get()
    binding = request.cookies.get(sessions.LOGIN_COOKIE) or ""
    if not BINDING_RE.fullmatch(binding) or not state:
        raise LoginExpired()
    key, pending = _txn_key(binding, state), keys.api_login_binding(binding=binding)
    async with rt.redis.pipeline(transaction=True) as pipe:
        pipe.hgetall(key)
        pipe.delete(key)
        pipe.srem(pending, state)
        pipe.scard(pending)
        data, _, _, others = await pipe.execute()
    now = await rt.now()
    if (
        not data
        or data.get("kind") != kind
        or not hmac.compare_digest(data.get("state", ""), state)
        or now - float(data.get("created", 0)) > LOGIN_TTL_S
    ):
        raise LoginExpired()
    if error or not code:
        raise unauthenticated("Sign-in was not completed")
    try:
        secret = rt.settings.require(secret_name)
        claims, body = await rt.oidc.redeem(
            client_id,
            secret,
            code,
            verifier=data["verifier"],
            nonce=data["nonce"],
            redirect_uri=redirect_uri,
            max_age=max_age,
        )
    except (GrantRejected, TokenInvalid):
        raise unauthenticated("Sign-in failed, please try again") from None
    except KeycloakUnavailable:
        raise unavailable() from None
    return Finished(claims, Tokens.from_response(body, now), data, int(others))


async def _signed_in_before(rt: runtime.Runtime, request: Request) -> str:
    """Whose website session this browser holds, also one that ended (signing out clears the cookie); else ""."""
    sid = request.cookies.get(sessions.SESSION_COOKIE)
    if not sid:
        return ""
    async with rt.db() as db:
        row = await db.get(WebSession, sessions.id_hash(rt, sid))
    return row.user_id if row is not None and row.kind == "web" else ""


@router.get("/api/web/auth/login", response_class=RedirectResponse)
async def login(request: Request, return_to: str = "/metrics", create: bool = False) -> RedirectResponse:
    """302 to Keycloak (Authorization Code + PKCE); `return_to` must be a same-site path. `create`: Keycloak's
    sign-up page instead of the sign-in form (`prompt=create`; the join page's "Create an account")."""
    rt = runtime.get()
    await ratelimit.hit(rt, "signin", ratelimit.client_ip(request))
    s = rt.settings
    extra = {"prompt": "create"} if create else {}
    redirect_uri, who = f"{s.origin}/api/web/auth/callback", await _signed_in_before(rt, request)
    return await start_login(request, "web", s.web_client_id, redirect_uri, safe_return(return_to), who=who, **extra)


# Passkeys: right after a fresh browser sign-in (the password entered for this login, not a silent sign-in through
# an earlier Keycloak session, e.g. the gate's) Keycloak offers to register one (application-initiated action,
# "Not now" cancels it, `skip_if_exists` skips it for a user who has one). Only when fresh: for an older sign-in
# Keycloak would ask for the password again first (the action's max_auth_age, 5 minutes). A sign-up counts as a fresh
# sign-in: the realm's `keyconnect registration` flow records level 1 for the password just chosen.
PASSKEY_ACTION = "webauthn-register-passwordless"
PASSKEY_OFFER_WINDOW_S = 60


async def _passkey_offer_due(rt: runtime.Runtime, user_id: str) -> bool:
    """At most one offer per person in 30 days, in any browser; the redis-kc key expires by itself."""
    key, ttl = keys.api_passkey_offered(user_id=user_id), keys.SPECS["api_passkey_offered"].ttl_s
    try:
        return bool(await rt.redis.set(key, "1", nx=True, ex=ttl))
    except RedisError:
        raise unavailable() from None


@router.get("/api/web/auth/passkey", response_class=RedirectResponse)
async def add_passkey(request: Request, return_to: str = "/metrics") -> RedirectResponse:
    """The web client's "Add a passkey": a plain sign-in first (silent as a rule), so the callback knows that Keycloak's
    browser session is this person's; then Keycloak's registration, then signed in to `return_to`."""
    rt = runtime.get()
    await ratelimit.hit(rt, "signin", ratelimit.client_ip(request))
    s = rt.settings
    redirect_uri = f"{s.origin}/api/web/auth/callback"
    who = await _signed_in_before(rt, request)
    return await start_login(
        request, "web", s.web_client_id, redirect_uri, safe_return(return_to), step="add-passkey", who=who
    )


@router.get("/api/web/auth/callback", response_class=RedirectResponse)
async def callback(request: Request, state: str, code: str | None = None, error: str | None = None) -> RedirectResponse:
    """Checks the login transaction, sets the `__Host-` session cookie, 302 to `return_to`."""
    rt = runtime.get()
    s = rt.settings
    redirect_uri = f"{s.origin}/api/web/auth/callback"
    try:
        done = await finish_login(
            request, "web", s.web_client_id, "web_client_secret", redirect_uri, state, code, error
        )
    except LoginExpired:
        if request.headers.get("sec-fetch-mode") != "navigate":
            raise
        # a browser lands here: start over on Keycloak's form (`prompt=login`: a browser that keeps blocking
        # the login cookie cannot loop through Keycloak's SSO session); anonymous, so limited like `login`
        await ratelimit.hit(rt, "signin", ratelimit.client_ip(request))
        return await start_login(request, "web", s.web_client_id, redirect_uri, "/metrics", prompt="login")
    claims, sub, return_to = done.claims, str(done.claims["sub"]), safe_return(done.txn.get("return_to"))
    # signed in during this login (auth_time in whole seconds), not silently through an earlier Keycloak session
    fresh = float(claims.get("auth_time") or 0) >= float(done.txn.get("wall") or 0) - 1
    if done.txn.get("who") not in (None, "", sub) and not fresh:
        # Keycloak's one browser session is somebody else's now (e.g. they signed in through the desktop app): its form
        # names them and offers another account. Whoever signs in there is the choice of the person at the screen.
        return await start_login(request, "web", s.web_client_id, redirect_uri, return_to, prompt="login")
    # D3: the user record is created or updated from `sub`, the verified email and the name; the first admin (D4).
    # No group needed to sign in: the web client then shows "You need an invite" or "Your access is suspended".
    await identity_service.membership().signed_in(
        sub,
        email=claims.get("email"),
        email_verified=bool(claims.get("email_verified")),
        name=claims.get("name"),
        username=claims.get("preferred_username"),
        first_admin_email=s.first_admin_email,
    )
    if done.txn.get("step") == "add-passkey":
        return await start_login(
            request,
            "web",
            s.web_client_id,
            redirect_uri,
            return_to,
            step="passkey",
            who=sub,
            kc_action=PASSKEY_ACTION,
        )
    if (
        done.txn.get("step") != "passkey"
        and request.headers.get("sec-fetch-mode") == "navigate"  # only a browser can register a passkey
        and time.time() - float(claims.get("auth_time") or 0) <= PASSKEY_OFFER_WINDOW_S
        and fresh
        # Keycloak asks for level 2 first when the user has an authenticator app (a code) or a passkey (once more, also
        # right after a passkey sign-in; `skip_if_exists` is looked at later): no offer then
        and not await second_check.has_second_check(rt, sub)
        and await _passkey_offer_due(rt, sub)  # last: it marks the offer as made
    ):
        return await start_login(
            request,
            "web",
            s.web_client_id,
            redirect_uri,
            return_to,
            step="passkey",
            who=sub,
            kc_action=f"{PASSKEY_ACTION}:skip_if_exists",
        )
    async with rt.db() as db:
        sid = await sessions.create(
            rt,
            db,
            kind="web",
            host=s.main_host,
            user_id=sub,
            tokens=done.tokens,
            keycloak_sid=claims.get("sid"),
            auth_time=claims.get("auth_time"),
            acr=claims.get("acr"),
        )
        await db.commit()
    resp = RedirectResponse(return_to, 302)
    set_cookie(resp, sessions.SESSION_COOKIE, sid, sessions.ABSOLUTE_S, "strict")
    finish_cookies(resp, done)  # kept while another tab's sign-in is pending
    return resp


@router.post("/api/web/auth/logout", dependencies=[Depends(web_csrf)])
async def logout(request: Request, response: Response) -> LogoutResult:
    """Ends the KeyConnect session and its Keycloak browser session (the desktop offline session stays)."""
    rt = runtime.get()
    s = rt.settings
    sid = request.cookies.get(sessions.SESSION_COOKIE, "")
    async with rt.db() as db:
        row = await sessions.load(rt, db, sid, "web")
        if row is not None:
            refresh = sessions.tokens_of(rt, row).refresh_token
            await sessions.revoke(rt, db, row)
            await db.commit()
            if refresh:
                try:
                    await rt.oidc.logout(s.web_client_id, s.require("web_client_secret"), refresh)
                except KeycloakUnavailable:
                    pass  # the KeyConnect session is gone; Keycloak's ends at the browser redirect below
    clear_cookie(response, sessions.SESSION_COOKIE, "strict")
    return LogoutResult(end_session_url=rt.oidc.end_session_url(s.web_client_id, f"{s.origin}/"))


def _gate_host(request: Request) -> str:
    host = gate.request_admin_host(runtime.get().settings, request)
    if host is None:
        raise KeyConnectError(404, Code.NOT_FOUND, "Not found")
    return host


@router.get("/api/web/auth/gate/login", response_class=RedirectResponse)
async def gate_login(request: Request, rd: str = "/", fresh: int = 0) -> RedirectResponse:
    """Admin hosts: `max_age` 12 h; level 2 (`acr_values=mfa`) only when the admin this browser last signed in as
    (signed hint cookie) has a recorded second check older than the period, else level 1 (one check). `fresh=1`:
    `max_age` 0, a new sign-in now (the plugin's temporary-password actions need one younger than 15 minutes,
    admin-plugin)."""
    rt = runtime.get()
    host = _gate_host(request)
    await ratelimit.hit(rt, "signin", ratelimit.client_ip(request))
    acr = gate.LEVEL_1_ACR
    hinted = sessions.gate_hint_user(rt, request.cookies.get(GATE_HINT_COOKIE))
    if hinted:
        async with rt.db() as db:
            user = await db.get(User, hinted)
        if user is not None and not gate.within_period(rt.settings, user.second_check_at, await rt.now()):
            acr = gate.GATE_ACR
    return await _gate_authorize(request, host, safe_return(rd, "/"), acr=acr, max_age="0" if fresh else None)


async def _gate_authorize(
    request: Request,
    host: str,
    return_to: str,
    step: str = "",
    acr: str = gate.GATE_ACR,
    max_age: str | None = None,
) -> RedirectResponse:
    s = runtime.get().settings
    redirect_uri = f"{gate.admin_origin(s, host)}/api/web/auth/gate/callback"
    return await start_login(
        request,
        "gate",
        s.gate_client_id,
        redirect_uri,
        return_to,
        host=host,
        step=step,
        max_age=max_age or str(gate.MAX_AUTH_AGE_S),
        acr_values=acr,
    )


@router.get("/api/web/auth/gate/callback", response_class=RedirectResponse)
async def gate_callback(
    request: Request, state: str, code: str | None = None, error: str | None = None
) -> RedirectResponse:
    """Issues the host-scoped gate session to a realm admin with a sign-in within 12 h and a second check within the
    period: `acr` 2 now (recorded in `users.second_check_at`), or a level-1 sign-in while the record is younger than
    `KEYCONNECT_ADMIN_CHECK_DAYS`. Otherwise one step-up round to Keycloak for level 2, then 403."""
    rt = runtime.get()
    s = rt.settings
    host = _gate_host(request)
    redirect_uri = f"{gate.admin_origin(s, host)}/api/web/auth/gate/callback"
    done = await finish_login(
        request,
        "gate",
        s.gate_client_id,
        "gate_client_secret",
        redirect_uri,
        state,
        code,
        error,
        max_age=gate.MAX_AUTH_AGE_S,
    )
    claims, txn = done.claims, done.txn
    if txn.get("host") != host:
        raise unauthenticated("Sign-in expired, please try again")
    if time.time() - float(claims.get("auth_time") or 0) > gate.MAX_AUTH_AGE_S:
        raise unauthenticated("Please sign in again")
    await identity_service.membership().signed_in(  # an OIDC sign-in like the web one (D3, D4)
        str(claims["sub"]),
        email=claims.get("email"),
        email_verified=bool(claims.get("email_verified")),
        name=claims.get("name"),
        username=claims.get("preferred_username"),
        first_admin_email=s.first_admin_email,
    )
    who = await auth.resolve(str(claims["sub"]), "gate", None)
    if not who.is_admin:
        raise forbidden("Admin sites are for KeyConnect admins only")
    level2, now = gate.second_factor(claims.get("acr")), await rt.now()
    async with rt.db() as db:
        user = await db.get(User, who.user_id)
        previous = user.second_check_at if user is not None else None
        if not level2 and not gate.within_period(s, previous, now):
            if txn.get("step"):
                raise forbidden("Admin sites need two-step verification")
            # second check due: back to Keycloak for level 2 (step-up, E3006); the sign-in itself is kept there
            return await _gate_authorize(request, host, safe_return(txn.get("return_to"), "/"), step="1")
        if level2 and user is not None:
            user.second_check_at = sessions.dt(now)
        sid = await sessions.create(
            rt,
            db,
            kind="gate",
            host=host,
            user_id=who.user_id,
            tokens=done.tokens,
            keycloak_sid=claims.get("sid"),
            auth_time=claims.get("auth_time"),
            acr=claims.get("acr"),
        )
        await db.commit()
    if level2:
        await second_check.announce_if_new(rt, who.user_id, previous, now, gate.admin_origin(s, host))
    resp = RedirectResponse(safe_return(txn.get("return_to"), "/"), 302)
    set_cookie(resp, sessions.GATE_COOKIE, sid, sessions.GATE_S, "lax")
    set_cookie(resp, GATE_HINT_COOKIE, sessions.gate_hint(rt, who.user_id), sessions.GATE_HINT_S, "lax")
    finish_cookies(resp, done)
    return resp


LOGOUT_TOKEN_MAX_AGE_S = 120  # Keycloak posts at once; an older token is a replay


def _fresh(iat: object, now: float) -> bool:
    return isinstance(iat, int | float) and abs(now - float(iat)) <= LOGOUT_TOKEN_MAX_AGE_S


@router.post("/api/keycloak/backchannel-logout", status_code=200, response_model=None)
async def backchannel_logout(logout_token: Annotated[str, Form()]) -> None:
    """Accepts only a realm-signed, fresh (`iat` within 2 minutes) logout token (iss, aud, alg) whose `jti` was not
    seen before (`kc:api:logoutjti:{jti}`, SET NX EX 300; replay -> 400) and ends the matching session."""
    rt = runtime.get()
    s = rt.settings
    bad = KeyConnectError(400, Code.INVALID_SIGNATURE, "Logout token not accepted")
    try:
        claims = await rt.oidc.verify(logout_token, check_exp=False)
    except TokenInvalid:
        raise bad from None
    except KeycloakUnavailable:
        raise unavailable() from None
    aud = claims.get("aud")
    auds = set(aud) if isinstance(aud, list) else {aud}
    events = claims.get("events")
    if (
        not auds & {s.web_client_id, s.gate_client_id}
        or "nonce" in claims
        or not isinstance(events, dict)
        or BACKCHANNEL_EVENT not in events
        or not (claims.get("sid") or claims.get("sub"))
        or not _fresh(claims.get("iat"), await rt.now())
        or not isinstance(claims.get("jti"), str)
        or not claims["jti"]
    ):
        raise bad
    # outlives the 120 s freshness window, so a replayed token is either stale or a seen jti
    if not await rt.redis.set(keys.api_logout_jti(jti=claims["jti"]), "1", nx=True, ex=300):
        raise bad
    async with rt.db() as db:
        await sessions.revoke_keycloak(rt, db, keycloak_sid=claims.get("sid"), user_id=claims.get("sub"))
        await db.commit()
