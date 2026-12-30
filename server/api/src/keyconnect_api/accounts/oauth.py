"""Provider OAuth on the server: PKCE, authorize URL, loopback redirect check, code exchange, refresh,
device code (RFC 8628), Copilot token exchange, provider account id (subscription-accounts).

Every call goes through the outbound guard (`outbound.fetch`, security review 14.2 M4): only the hosts of the
definition's own URLs, https, every resolved address public, the connection pinned to the checked address, no
redirects, a 30 s timeout and a 5,000,000-byte answer cap (gap G10). A Copilot `api_base` from the exchange
answer must be https on the definition's `apiBaseHosts`. Provider error text
never leaves this module: errors carry only a class (`invalid_grant` = needs login, `invalid_client` =
retry + operator alert, `retry` = everything else, gap G31).
"""

import base64
import hashlib
import json
import logging
import secrets
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from .. import outbound
from .definitions import Definition

log = logging.getLogger("keyconnect.accounts")

TIMEOUT_S = 30.0
MAX_BYTES = 5_000_000
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")
ErrorKind = Literal["invalid_grant", "invalid_client", "retry"]


class ProviderError(Exception):
    def __init__(self, kind: ErrorKind, detail: str, status: int | None = None, retry_after_s: int | None = None):
        super().__init__(f"{kind}: {detail}")
        self.kind, self.detail, self.status = kind, detail, status
        self.retry_after_s = retry_after_s  # the provider's Retry-After (seconds), when it sent one


class RedirectRejected(Exception):
    pass


@dataclass(frozen=True)
class TokenSet:
    access: str
    refresh: str | None
    expires_in: int | None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)


@dataclass(frozen=True)
class DeviceStart:
    device_code: str
    user_code: str
    verification_uri: str
    interval_s: int
    expires_in_s: int


@dataclass(frozen=True)
class DevicePoll:
    status: Literal["pending", "slow_down", "done", "expired", "denied"]
    tokens: TokenSet | None = None
    interval_s: int | None = None


@dataclass(frozen=True)
class Exchanged:
    token: str
    expires_at: float
    api_base: str | None


# ---------------------------------------------------------------- PKCE, state, URLs (pure)
def pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    return verifier, challenge_of(verifier)


def challenge_of(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def new_state() -> str:
    return secrets.token_urlsafe(32)


def state_hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def redirect_uri(d: Definition) -> str:
    assert d.oauth is not None
    return f"http://localhost:{d.oauth.loopback.port}{d.oauth.loopback.path}"


def authorize_url(d: Definition, state: str, challenge: str) -> str:
    assert d.oauth is not None
    q = {
        **d.oauth.extra_authorize,
        "response_type": "code",
        "client_id": d.oauth.client_id,
        "redirect_uri": redirect_uri(d),
        "scope": d.oauth.scopes,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{d.oauth.authorize_url}?{urlencode(q)}"


def check_redirect(d: Definition, url: str) -> tuple[str | None, str, str | None]:
    """(code, state, provider error) of a posted loopback URL, or RedirectRejected. Host must be a loopback
    name, port and path exactly the definition's (no trailing slash, no user info)."""
    assert d.oauth is not None
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError as e:
        raise RedirectRejected("malformed URL") from e
    if u.scheme != "http" or u.username is not None or u.password is not None or "@" in u.netloc:
        raise RedirectRejected("not a loopback URL")
    if u.hostname not in LOOPBACK_HOSTS or port != d.oauth.loopback.port or u.path != d.oauth.loopback.path:
        raise RedirectRejected("redirect does not match the provider loopback")
    q = parse_qs(u.query)
    state = (q.get("state") or [""])[0]
    if not state:
        raise RedirectRejected("no state")
    code = q["code"][0] if q.get("code") else None
    err = q["error"][0] if q.get("error") else None
    if not code and not err:
        raise RedirectRejected("no code")
    return code, state, err


def _jwt_claims(token: str) -> dict[str, Any]:
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}


def _dig(obj: Any, path: list[str]) -> Any:
    for p in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(p)
    return obj


def classify(status: int | None, body: dict[str, Any] | None) -> ErrorKind:
    err = (body or {}).get("error")
    if isinstance(err, dict):
        err = err.get("type") or err.get("code")
    if err == "invalid_grant":
        return "invalid_grant"
    if err == "invalid_client":
        return "invalid_client"
    return "retry"


# ---------------------------------------------------------------- HTTP
def provider_hosts(d: Definition) -> frozenset[str]:
    """The outbound allowlist of one provider: the hosts of every URL its definition calls."""
    urls = [
        *((d.oauth.token_url,) if d.oauth else ()),
        *((d.device.device_code_url, d.device.token_url) if d.device else ()),
        *((d.exchange.url,) if d.exchange else ()),
        *((d.identity.url,) if d.identity and d.identity.url else ()),
        *((d.quota.usage_url,) if d.quota.usage_url else ()),
        *((d.quota.usage_project.url,) if d.quota.usage_project else ()),
        *((d.models.url,) if d.models else ()),
        *((d.plans.detect.url,) if d.plans and d.plans.detect.url else ()),
    ]
    return frozenset(h for u in urls if (h := urlsplit(u).hostname))


def api_base_allowed(d: Definition, base: str) -> bool:
    """https, no userinfo or port tricks, host equal to an `apiBaseHosts` entry or under a `.domain` entry."""
    u = urlsplit(base)
    host = u.hostname or ""
    if u.scheme != "https" or u.username or u.password or u.port not in (None, 443) or not host:
        return False
    return any(host == h.lstrip(".") or (h.startswith(".") and host.endswith(h)) for h in d.deployment.api_base_hosts)


class ProviderClient:
    """Talks to provider endpoints through the outbound guard. Tests pass a transport (the fake OAuth app) and a
    resolver; `private_hosts` (L2 overlays only) may resolve to compose-network addresses."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: outbound.Resolver = outbound.system_resolve,
        private_hosts: frozenset[str] = frozenset(),
    ):
        self.transport, self.resolver, self.private_hosts = transport, resolver, private_hosts

    async def _send(
        self,
        d: Definition,
        method: str,
        url: str,
        *,
        form: dict | None = None,
        js: dict | None = None,
        headers: dict | None = None,
    ) -> tuple[int, dict[str, Any]]:
        status, body, _ = await self._send_h(d, method, url, form=form, js=js, headers=headers)
        return status, body

    async def _send_h(
        self,
        d: Definition,
        method: str,
        url: str,
        *,
        form: dict | None = None,
        js: dict | None = None,
        headers: dict | None = None,
    ) -> tuple[int, dict[str, Any], httpx.Headers]:
        h = {"Accept": "application/json", **(headers or {})}
        content = None
        if form is not None:
            content = urlencode(form).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        policy = outbound.Policy(provider_hosts(d), MAX_BYTES, TIMEOUT_S, self.private_hosts)
        try:
            r = await outbound.fetch(
                url,
                policy,
                method=method,
                headers=h,
                json=js,
                content=content,
                resolver=self.resolver,
                transport=self.transport,
            )
        except outbound.OutboundRefused as e:
            raise ProviderError("retry", "host refused") from e
        except outbound.OutboundFailed as e:
            raise ProviderError("retry", "answer too large" if "body over" in str(e) else "transport") from e
        try:
            body = json.loads(r.content) if r.content else {}
        except ValueError:
            body = {}
        return r.status_code, body if isinstance(body, dict) else {"_": body}, r.headers

    async def _token_call(self, d: Definition, url: str, fields: dict[str, str], fmt: str) -> TokenSet:
        status, body = await self._send(
            d, "POST", url, form=fields if fmt == "form" else None, js=fields if fmt == "json" else None
        )
        if status >= 400 or "error" in body or not body.get("access_token"):
            raise ProviderError(classify(status, body), f"token endpoint {status}", status)
        exp = body.get("expires_in")
        return TokenSet(body["access_token"], body.get("refresh_token"), int(exp) if exp else None, body)

    async def exchange_code(self, d: Definition, code: str, verifier: str, state: str) -> TokenSet:
        o = d.oauth
        assert o is not None
        f = {
            "grant_type": "authorization_code",
            "client_id": o.client_id,
            "code": code,
            "redirect_uri": redirect_uri(d),
            "code_verifier": verifier,
        }
        if o.client_secret:
            f["client_secret"] = o.client_secret
        if o.send_state:
            f["state"] = state
        return await self._token_call(d, o.token_url, f, o.token_format)

    async def refresh(self, d: Definition, refresh_token: str) -> TokenSet:
        if d.oauth is not None:
            url, cid, secret, fmt = d.oauth.token_url, d.oauth.client_id, d.oauth.client_secret, d.oauth.token_format
        elif d.device is not None:
            url, cid, secret, fmt = d.device.token_url, d.device.client_id, None, "form"
        else:
            raise ProviderError("retry", "no refresh for this provider")
        f = {"grant_type": "refresh_token", "client_id": cid, "refresh_token": refresh_token}
        if secret:
            f["client_secret"] = secret
        t = await self._token_call(d, url, f, fmt)
        return t if t.refresh else TokenSet(t.access, refresh_token, t.expires_in, t.raw)

    async def device_start(self, d: Definition) -> DeviceStart:
        dv = d.device
        assert dv is not None
        f = {"client_id": dv.client_id, **({"scope": dv.scope} if dv.scope else {})}
        status, b = await self._send(d, "POST", dv.device_code_url, form=f, headers=dv.headers)
        if status >= 400 or not b.get("device_code"):
            raise ProviderError(classify(status, b), f"device code {status}", status)
        return DeviceStart(
            b["device_code"],
            b["user_code"],
            b.get("verification_uri") or b.get("verification_uri_complete") or "",
            int(b.get("interval") or 5),
            int(b.get("expires_in") or 900),
        )

    async def device_poll(self, d: Definition, device_code: str) -> DevicePoll:
        dv = d.device
        assert dv is not None
        f = {
            "client_id": dv.client_id,
            "device_code": device_code,
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        }
        status, b = await self._send(d, "POST", dv.token_url, form=f, headers=dv.headers)
        err = b.get("error")
        if b.get("access_token") and not err:
            exp = b.get("expires_in")
            return DevicePoll("done", TokenSet(b["access_token"], b.get("refresh_token"), int(exp) if exp else None, b))
        if err == "authorization_pending":
            return DevicePoll("pending")
        if err == "slow_down":
            return DevicePoll("slow_down", interval_s=int(b["interval"]) if b.get("interval") else None)
        if err == "expired_token":
            return DevicePoll("expired")
        if err == "access_denied":
            return DevicePoll("denied")
        raise ProviderError(classify(status, b), f"device token {status}", status)

    async def exchange(self, d: Definition, github_token: str) -> Exchanged:
        """Copilot token exchange. A GitHub 401 means the GitHub grant is gone (needs login, G31)."""
        ex = d.exchange
        assert ex is not None
        status, b = await self._send(d, "GET", ex.url, headers={**ex.headers, "Authorization": f"token {github_token}"})
        if status == 401:
            raise ProviderError("invalid_grant", "exchange 401", status)
        if status >= 400 or not b.get("token") or not b.get("expires_at"):
            raise ProviderError("retry", f"exchange {status}", status)
        path = d.deployment.api_base_from_exchange
        base = _dig(b, path) if path else None
        if base is not None and not (isinstance(base, str) and api_base_allowed(d, base)):
            raise ProviderError("retry", "exchange api_base not allowed", status)  # never written to LiteLLM
        return Exchanged(b["token"], float(b["expires_at"]), base)

    async def usage_answer(self, d: Definition, token: str) -> tuple[int, dict[str, Any], httpx.Headers]:
        """The usage endpoint's answer, whatever its status. Copilot takes the GitHub token (`token` scheme), Z.ai the
        bare key, Gemini a POST with the account's project."""
        q = d.quota
        assert q.usage_url
        auth = token if q.usage_auth == "key" else f"{'token' if d.exchange is not None else 'Bearer'} {token}"
        h = {**q.usage_headers, "Authorization": auth}
        if q.usage_project is None:
            return await self._send_h(d, "GET", q.usage_url, headers=h)
        status, b, rh = await self._send_h(d, "POST", q.usage_project.url, js=q.usage_project.body, headers=h)
        if status >= 400:
            return status, b, rh
        project = b.get("cloudaicompanionProject")
        if isinstance(project, dict):
            project = project.get("id")
        if not isinstance(project, str) or not project:
            raise ProviderError("retry", "no project")
        return await self._send_h(d, "POST", q.usage_url, js={"project": project}, headers=h)

    async def usage(self, d: Definition, token: str) -> dict[str, Any]:
        """The provider's usage endpoint (quota snapshots)."""
        status, b, rh = await self.usage_answer(d, token)
        if status >= 400:
            ra = rh.get("retry-after", "")
            raise ProviderError("retry", f"usage {status}", status, int(ra) if ra.isdigit() else None)
        return b

    async def models(self, d: Definition, token: str, etag: str | None) -> tuple[dict[str, Any] | None, str | None]:
        """The provider's model list; `(None, etag)` when unchanged (304)."""
        m = d.models
        assert m is not None
        h = {**m.headers, **({"x-api-key": token} if m.auth == "x-api-key" else {"Authorization": f"Bearer {token}"})}
        if etag:
            h["If-None-Match"] = etag
        status, b, rh = await self._send_h(d, "GET", m.url, headers=h)
        if status == 304:
            return None, etag
        if status >= 400:
            raise ProviderError("retry", f"models {status}", status)
        return b, rh.get("etag")

    async def plan(self, d: Definition, access: str, id_token: str | None = None) -> str | None:
        """The provider's raw plan value (`plans.detect`), or None when it can't tell; never raises."""
        p = d.plans.detect if d.plans else None
        if p is None:
            return None
        if p.source == "url":
            assert p.url
            try:
                status, body = await self._send(
                    d,
                    "POST" if p.body is not None else "GET",
                    p.url,
                    js=p.body,
                    headers={**p.headers, "Authorization": f"Bearer {access}"},
                )
            except ProviderError as e:
                log.info("plan detection failed for %s: %s", d.id, e.kind)
                return None
            if status >= 400:
                log.info("plan detection answered %s for %s", status, d.id)
                return None
        else:
            body = _jwt_claims(access if p.source == "access_jwt" else id_token or "")
        for path in p.paths:
            v = _dig(body, path)
            if isinstance(v, str) and v in d.plans.names:  # type: ignore[union-attr]
                return v
        return None

    async def account_id(self, d: Definition, t: TokenSet) -> str:
        return (await self.identity(d, t))[0]

    async def profile_email(self, d: Definition, access: str) -> str | None:
        """The email (or login) of a connected account from its profile endpoint, or None; never raises."""
        idn = d.identity
        if idn is None:
            return None
        if idn.profile is not None:
            url, headers, paths = idn.profile.url, idn.profile.headers, idn.profile.email_paths
        elif idn.source == "userinfo" and idn.url and (idn.email_path or idn.login_path):
            url, headers, paths = idn.url, idn.headers, [idn.email_path or []]
        else:
            return None
        auth = "token" if d.exchange else "Bearer"
        try:
            status, b = await self._send(d, "GET", url, headers={**headers, "Authorization": f"{auth} {access}"})
        except ProviderError as e:
            log.info("profile read failed for %s: %s", d.id, e.kind)
            return None
        if status >= 400:
            log.info("profile read answered %s for %s", status, d.id)
            return None
        for p in paths:
            if who := _who(b, p, None):
                return who
        return _who(b, None, idn.login_path)

    async def identity(self, d: Definition, t: TokenSet) -> tuple[str, str | None]:
        """(provider account id, provider email or login or None); shown to the owner only."""
        idn = d.identity
        assert idn is not None
        if idn.source != "userinfo":
            b: Any = _token_body(d, t)
        else:
            assert idn.url
            auth = "token" if d.exchange else "Bearer"
            status, b = await self._send(
                d, "GET", idn.url, headers={**idn.headers, "Authorization": f"{auth} {t.access}"}
            )
            if status >= 400:
                raise ProviderError("retry", f"userinfo {status}", status)
        v = _dig(b, idn.path)
        if v in (None, ""):
            raise ProviderError("retry", "no provider account id")
        return str(v), _who(b, idn.email_path, idn.login_path)


def _token_body(d: Definition, t: TokenSet) -> Any:
    idn = d.identity
    assert idn is not None
    if idn.source == "access_jwt":
        return _jwt_claims(t.access)
    if idn.source == "id_jwt":
        return _jwt_claims(str(t.raw.get("id_token") or ""))
    return t.raw


def _who(b: Any, email_path: list[str] | None, login_path: list[str] | None) -> str | None:
    """The provider email, else its login (GitHub without a public email), else None."""
    email = _dig(b, email_path) if email_path else None
    if isinstance(email, str) and "@" in email:
        return email[:320]
    login = _dig(b, login_path) if login_path else None
    return login[:320] if isinstance(login, str) and login.strip() else None


def who_in(d: Definition, t: TokenSet) -> str | None:
    """The email (or login) a token answer carries (a refresh answer too); None for userinfo sources."""
    idn = d.identity
    if idn is None or idn.source == "userinfo":
        return None
    return _who(_token_body(d, t), idn.email_path, idn.login_path)
