"""Fake provider OAuth server (WP-accounts): token endpoint (authorization code + PKCE check, refresh with
rotation), RFC 8628 device code, Copilot token exchange and userinfo, for every provider definition.

Routes by path shape, not host, so one instance stands in for every provider: L1 mounts `app` with
`httpx.ASGITransport` (any URL reaches it); L2 serves it with uvicorn. Test control is in-process
(`approve`, `script`, `revoke`, `calls`) or over `/_control/*` for a served instance.
"""

import base64
import hashlib
import json
import secrets
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from keyconnect_api.accounts.oauth import challenge_of

# quota usage endpoints: Claude, ChatGPT, Copilot, Z.ai, Kimi (Gemini's is a POST)
USAGE_PATHS = ("oauth/usage", "wham/usage", "copilot_internal/user", "quota/limit", "coding/v1/usages")


class _Dropped(Response):
    """Scripted status 0: the connection drops mid-answer (declared length never sent), the stand-in for a
    TCP reset; the client sees a transport error."""

    async def __call__(self, scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"100")]})
        await send({"type": "http.response.body", "body": b"{", "more_body": False})


def jwt(claims: dict[str, Any]) -> str:
    enc = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"eyJhbGciOiJub25lIn0.{enc}.sig"


class FakeOAuth:
    def __init__(self) -> None:
        self.reset()
        self.app = self._build()

    def reset(self) -> None:
        self.codes: dict[str, dict[str, Any]] = {}
        self.refresh_tokens: dict[str, str] = {}  # refresh -> provider account id
        self.access_tokens: dict[str, str] = {}  # access -> provider account id
        self.github_tokens: dict[str, str] = {}
        # account -> what the provider says about its plan: the Claude profile / Gemini loadCodeAssist answer, and
        # claims merged into the access and id tokens (ChatGPT `https://api.openai.com/auth`)
        self.plans: dict[str, dict[str, Any]] = {}
        self.revoked: set[str] = set()
        self.devices: dict[str, dict[str, Any]] = {}
        self.scripts: dict[str, list[tuple[Any, ...]]] = {}
        self.delay_s: dict[str, float] = {}
        self.usage: dict[str, Any] = {}  # end of the usage path -> its lasting answer; none = no usage endpoint (404)
        self.calls: list[dict[str, Any]] = []
        self.expires_in = 28800
        self.copilot_expires_in = 1800
        self.rotate = True
        self.access_prefix = "sk-ant-oat01-"
        self.models = ["claude-sonnet-4-5-20250929", "claude-opus-4-1-20250805", "claude-haiku-4-5-20251001"]

    # ------------------------------------------------------------ test control
    def approve(self, authorize_url: str, account: str = "acct-1") -> str:
        """Plays the browser: the user signs in as `account`; returns the loopback redirect URL."""
        q = {k: v[0] for k, v in parse_qs(urlsplit(authorize_url).query).items()}
        code = secrets.token_urlsafe(12)
        self.codes[code] = {"challenge": q["code_challenge"], "account": account, "client_id": q["client_id"]}
        return f"{q['redirect_uri']}?{urlencode({'code': code, 'state': q['state']})}"

    def device_approve(self, user_code: str, account: str = "acct-1", pending_polls: int = 0) -> None:
        for d in self.devices.values():
            if d["user_code"] == user_code:
                d.update(account=account, pending=pending_polls)

    def device_script(self, user_code: str, answers: list[str]) -> None:
        """Answers for the next polls of that device code: authorization_pending|slow_down|access_denied|..."""
        for d in self.devices.values():
            if d["user_code"] == user_code:
                d["script"] = list(answers)

    def script(self, kind: str, *answers: tuple[Any, ...]) -> None:
        """Next answers for `kind` (code|refresh|device_start|exchange|userinfo|usage|plan), before normal
        behaviour."""
        self.scripts.setdefault(kind, []).extend(answers)

    def revoke(self, refresh_token: str) -> None:
        self.revoked.add(refresh_token)

    def count(self, kind: str, path: str | None = None) -> int:
        return sum(1 for c in self.calls if c["kind"] == kind and (path is None or c["path"] == path))

    # ------------------------------------------------------------ token minting
    def _pair(self, account: str, refresh: bool = True) -> dict[str, Any]:
        access = self.access_prefix + secrets.token_urlsafe(16)
        if self.access_prefix == "jwt":
            access = jwt({"sub": account, "n": secrets.token_hex(4), **self.plans.get(account, {})})
        self.access_tokens[access] = account
        body: dict[str, Any] = {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": self.expires_in,
            "id_token": jwt({"sub": account, "email": f"{account}@example.com", **self.plans.get(account, {})}),
            "account": {"uuid": account, "email_address": f"{account}@example.com"},
        }
        if refresh:
            rt = "rt-" + secrets.token_urlsafe(16)
            self.refresh_tokens[rt] = account
            body["refresh_token"] = rt
        return body

    # ------------------------------------------------------------ app
    def _build(self) -> FastAPI:
        app = FastAPI()
        fake = self

        async def _record(request: Request, kind: str) -> dict[str, Any]:
            raw = await request.body()
            ctype = request.headers.get("content-type", "")
            if "json" in ctype and raw:
                body = json.loads(raw)
            else:
                body = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
            fake.calls.append(
                {
                    "kind": kind,
                    "path": request.url.path,
                    "host": request.url.hostname,
                    "body": body,
                    "auth": request.headers.get("authorization"),
                    "t": time.time(),
                    "client": request.client.host if request.client else None,
                }
            )
            return body

        async def _delay(kind: str) -> None:
            if fake.delay_s.get(kind):
                await anyio.sleep(fake.delay_s[kind])

        def _scripted(kind: str) -> Response | None:
            s = fake.scripts.get(kind)
            if s:
                status, body, *headers = s.pop(0)  # optional third item: response headers
                return (
                    _Dropped()
                    if status == 0
                    else JSONResponse(body, status_code=status, headers=headers[0] if headers else None)
                )
            return None

        async def _usage(path: str, request: Request) -> Response:
            await _record(request, "usage")
            await _delay("usage")
            if r := _scripted("usage"):
                return r
            for end, answer in fake.usage.items():
                if path.endswith(end):
                    return JSONResponse(answer)
            return JSONResponse({"error": "no usage scripted"}, status_code=404)

        def _err(error: str, status: int = 400) -> JSONResponse:
            return JSONResponse({"error": error}, status_code=status)

        @app.post("/_control/reset")
        async def _reset() -> dict:
            fake.reset()
            return {}

        @app.post("/_control/approve")
        async def _approve(request: Request) -> dict:
            b = await request.json()
            return {"redirect_url": fake.approve(b["authorize_url"], b.get("account", "acct-1"))}

        @app.post("/_control/script")
        async def _script(request: Request) -> dict:
            b = await request.json()
            fake.script(b["kind"], *[(a[0], a[1]) for a in b["answers"]])
            if "delay_s" in b:
                fake.delay_s[b["kind"]] = b["delay_s"]
            for k in ("expires_in", "rotate", "access_prefix", "models"):
                if k in b:
                    setattr(fake, k, b[k])
            return {}

        @app.post("/_control/usage")
        async def _usage_answers(request: Request) -> dict:
            fake.usage = await request.json()  # {end of path: body}, e.g. {"quota/limit": {...}}; {} = no endpoint
            return {}

        @app.post("/_control/plan")
        async def _plan(request: Request) -> dict:
            b = await request.json()  # {account, answer}: the profile / tier answer and token claims of that account
            fake.plans[b["account"]] = b["answer"]
            return {}

        @app.post("/_control/device")
        async def _device(request: Request) -> dict:
            b = await request.json()
            if "answers" in b:
                fake.device_script(b["user_code"], b["answers"])
            else:
                fake.device_approve(b["user_code"], b.get("account", "acct-1"), b.get("pending", 0))
            return {}

        @app.get("/_control/tokens")
        async def _tokens() -> dict:
            return {
                "access": list(fake.access_tokens),
                "refresh": list(fake.refresh_tokens),
                "github": list(fake.github_tokens),
            }

        @app.get("/_control/calls")
        async def _calls(raw: int = 0) -> list:
            return [c if raw else {k: v for k, v in c.items() if k not in ("t", "client")} for c in fake.calls]

        @app.post("/{path:path}")
        async def post(path: str, request: Request) -> JSONResponse:
            if "device" in path:  # device code start (GitHub /login/device/code, Kimi device_authorization)
                await _record(request, "device_start")
                if r := _scripted("device_start"):
                    return r
                dc, uc = secrets.token_urlsafe(16), f"{secrets.randbelow(10**4):04d}-{secrets.randbelow(10**4):04d}"
                fake.devices[dc] = {"user_code": uc, "account": None, "pending": 0, "script": []}
                return JSONResponse(
                    {
                        "device_code": dc,
                        "user_code": uc,
                        "verification_uri": "https://github.com/login/device",
                        "interval": 5,
                        "expires_in": 900,
                    }
                )
            if path.endswith("retrieveUserQuota"):  # Gemini's usage per model
                return await _usage(path, request)
            if path.endswith("loadCodeAssist"):  # Gemini Code Assist tier (plan detection)
                await _record(request, "plan")
                if r := _scripted("plan"):
                    return r
                account = fake.access_tokens.get(request.headers.get("authorization", "").split(" ", 1)[-1])
                if account is None:
                    return _err("unauthorized", 401)
                return JSONResponse(fake.plans.get(account, {"currentTier": {"id": "free-tier"}}))
            body = await _record(request, "token")
            grant = body.get("grant_type")
            kind = {"authorization_code": "code", "refresh_token": "refresh"}.get(grant or "", "device_poll")
            fake.calls[-1]["kind"] = kind
            await _delay(kind)
            if r := _scripted(kind):
                return r
            if grant == "authorization_code":
                c = fake.codes.pop(body.get("code", ""), None)
                if c is None or challenge_of(body.get("code_verifier", "")) != c["challenge"]:
                    return _err("invalid_grant")
                return JSONResponse(fake._pair(c["account"]))
            if grant == "refresh_token":
                rt = body.get("refresh_token", "")
                if rt in fake.revoked or rt not in fake.refresh_tokens:
                    return _err("invalid_grant")
                account = fake.refresh_tokens[rt]
                pair = fake._pair(account, refresh=fake.rotate)
                if fake.rotate:
                    fake.revoked.add(rt)
                return JSONResponse(pair)
            d = fake.devices.get(body.get("device_code", ""))
            if d is None:
                return _err("expired_token")
            if d["script"]:
                return _err(d["script"].pop(0))
            if d["account"] is None or d["pending"] > 0:
                d["pending"] = max(0, d["pending"] - 1)
                return _err("authorization_pending")
            pair = fake._pair(d["account"])
            fake.github_tokens[pair["access_token"]] = d["account"]
            return JSONResponse(pair)

        @app.get("/{path:path}")
        async def get(path: str, request: Request) -> Response:
            auth = request.headers.get("authorization", "").split(" ", 1)[-1]
            if path.endswith("copilot_internal/v2/token"):
                await _record(request, "exchange")
                await _delay("exchange")
                if r := _scripted("exchange"):
                    return r
                if auth in fake.revoked or auth not in fake.access_tokens:
                    return JSONResponse({"message": "Bad credentials"}, status_code=401)
                tok = "tid=" + secrets.token_hex(8) + ";exp=1"
                fake.access_tokens[tok] = fake.access_tokens[auth]
                return JSONResponse(
                    {
                        "token": tok,
                        "expires_at": int(time.time()) + fake.copilot_expires_in,
                        "refresh_in": 1500,
                        "endpoints": {"api": "https://api.individual.githubcopilot.com"},
                    }
                )
            if path.endswith("oauth/profile"):  # Claude profile (plan detection)
                await _record(request, "plan")
                if r := _scripted("plan"):
                    return r
                if auth not in fake.access_tokens:
                    return JSONResponse({"error": "unauthorized"}, status_code=401)
                return JSONResponse(
                    {
                        "account": {"uuid": (who := fake.access_tokens[auth]), "email": f"{who}@example.com"},
                        **fake.plans.get(who, {}),
                    }
                )
            if path.endswith(USAGE_PATHS):
                return await _usage(path, request)
            if path.endswith("models"):  # provider model list (allow-lists), ETag over the list
                await _record(request, "models")
                if r := _scripted("models"):
                    return r
                if auth not in fake.access_tokens and request.headers.get("x-api-key") is None:
                    return JSONResponse({"error": "unauthorized"}, status_code=401)
                etag = '"' + hashlib.sha256(",".join(fake.models).encode()).hexdigest()[:16] + '"'
                if request.headers.get("if-none-match") == etag:
                    return Response(status_code=304, headers={"ETag": etag})
                return JSONResponse({"data": [{"id": m, "type": "model"} for m in fake.models]}, headers={"ETag": etag})
            await _record(request, "userinfo")
            if r := _scripted("userinfo"):
                return r
            account = fake.access_tokens.get(auth)
            if account is None:
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            return JSONResponse({"id": account, "login": account, "email": f"{account}@example.com", "sub": account})

        return app


def _tls_files(out: str, host: str) -> tuple[str, str]:
    """A test CA and a leaf for `host` (strict X.509 extensions, Python 3.13); writes `bundle.pem` =
    certifi + test CA for the api container's `SSL_CERT_FILE`."""
    import datetime as dt
    import ipaddress
    import pathlib

    if all(pathlib.Path(out, f).exists() for f in ("cert.pem", "key.pem", "bundle.pem")):
        return str(pathlib.Path(out, "cert.pem")), str(pathlib.Path(out, "key.pem"))  # api already trusts it
    import certifi
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = dt.datetime.now(dt.UTC)
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "keyconnect fake-oauth test CA")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName(host), x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    d = pathlib.Path(out)
    d.mkdir(parents=True, exist_ok=True)
    pem = serialization.Encoding.PEM
    (d / "key.pem").write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (d / "cert.pem").write_bytes(leaf.public_bytes(pem))
    (d / "ca.pem").write_bytes(ca.public_bytes(pem))
    tmp = d / "bundle.pem.tmp"
    tmp.write_bytes(pathlib.Path(certifi.where()).read_bytes() + b"\n" + ca.public_bytes(pem))
    tmp.rename(d / "bundle.pem")
    return str(d / "cert.pem"), str(d / "key.pem")


if __name__ == "__main__":  # L2: `python fake_oauth.py <cert dir> [host] [port]` serves it over TLS
    import sys

    import uvicorn

    cert, key = _tls_files(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "fake-oauth")
    port = int(sys.argv[3]) if len(sys.argv) > 3 else 9443
    uvicorn.run(FakeOAuth().app, host="0.0.0.0", port=port, ssl_certfile=cert, ssl_keyfile=key)
