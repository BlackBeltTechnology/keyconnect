"""WP-websec L1 fixtures: throwaway Postgres (Docker, schema at head), fakeredis, a fake Keycloak (RSA-signed
tokens, JWKS, token endpoint with rotating refresh tokens and reuse detection) and a wired app.

The Postgres fixtures mirror `unit/sync/conftest.py` (importlib mode cannot share conftest modules).
"""

import asyncio
import base64
import hashlib
import json
import secrets
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import fakeredis
import httpx
import pytest
import sqlalchemy as sa
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc import jwt as jose_jwt
from joserfc.jwk import OctKey, RSAKey
from keyconnect_api import settings as settings_mod
from keyconnect_api.app import create_app
from keyconnect_api.db import async_url, migrate, models, sync_url
from keyconnect_api.identity import store
from keyconnect_api.security import runtime, sessions
from keyconnect_api.security.oidc import OIDC
from keyconnect_plugin.clock import OFFSET_KEY
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

IMAGE = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"
ORIGIN = "https://kc.test"
ISSUER = f"{ORIGIN}/auth/realms/keyconnect"
ENV = {
    "KEYCONNECT_DOMAIN": "kc.test",
    "KEYCONNECT_TEST_CLOCK": "1",
    "KEYCONNECT_MIN_APP_VERSION": "1.0.0",
    "KEYCLOAK_WEB_CLIENT_SECRET": "web-secret",
    "KEYCLOAK_GATE_CLIENT_SECRET": "gate-secret",
    "KEYCLOAK_SESSIONS_CLIENT_SECRET": "sessions-secret",
    "KEYCONNECT_SESSION_SECRET": "session-secret",
    "KEYCONNECT_ENCRYPTION_KEY": "k1:" + base64.b64encode(b"\x01" * 32).decode(),
}


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


@pytest.fixture(scope="session")
def pg_base_url():
    if not _docker_ok():
        pytest.skip("docker not available")
    name = f"kc-websec-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD=pw", "-p", "127.0.0.1::5432", IMAGE],
        check=True,
        capture_output=True,
    )
    try:
        port = subprocess.run(["docker", "port", name, "5432/tcp"], check=True, capture_output=True, text=True)
        url = f"postgresql://postgres:pw@127.0.0.1:{port.stdout.strip().rsplit(':', 1)[1]}/postgres"
        engine = sa.create_engine(sync_url(url))
        deadline = time.time() + 60
        while True:
            try:
                with engine.connect() as c:
                    c.execute(sa.text("select 1"))
                break
            except sa.exc.OperationalError:
                if time.time() > deadline:
                    raise
                time.sleep(0.3)
        engine.dispose()
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


@pytest.fixture
def pg_url(pg_base_url):
    db = f"t_{uuid.uuid4().hex[:10]}"
    engine = sa.create_engine(sync_url(pg_base_url), isolation_level="AUTOCOMMIT")
    with engine.connect() as c:
        c.execute(sa.text(f"create database {db}"))
    engine.dispose()
    url = pg_base_url.rsplit("/", 1)[0] + f"/{db}"
    migrate.upgrade_head(url)
    return url


@pytest.fixture
async def db(pg_url):
    engine = create_async_engine(async_url(pg_url))
    made = async_sessionmaker(engine, expire_on_commit=False)
    store.configure(made)
    yield made
    store.configure(None)
    await engine.dispose()


@dataclass
class FakeKeycloak:
    """Keycloak's token, certs and logout endpoints, with the same refresh semantics as the realm."""

    key: Any = field(default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048))
    kid: str = "k1"
    codes: dict[str, dict] = field(default_factory=dict)
    refresh_ok: dict[str, tuple[str, str]] = field(default_factory=dict)  # refresh token -> (keycloak sid, sub)
    used: set[str] = field(default_factory=set)
    ended: set[str] = field(default_factory=set)  # keycloak sids
    refresh_calls: int = 0
    refresh_delay: float = 0.0
    down: bool = False
    deleted_offline: list[str] = field(default_factory=list)  # admin API deletes (kc-sessions)

    id_alg: str = "RS256"  # alg of the next ID tokens ("none", "HS256": forged)
    id_kid: str | None = None  # kid of the next ID tokens (signed by another key when set)

    def sign(self, claims: dict, alg: str = "RS256", key: Any = None, kid: str | None = None) -> str:
        if alg == "none":
            part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
            return f"{part({'alg': 'none', 'typ': 'JWT'})}.{part(claims)}."
        header = {"alg": alg, "kid": kid or self.kid}
        if alg.startswith("HS"):
            return jose_jwt.encode(header, claims, OctKey.import_key(b"x" * 32), algorithms=[alg])
        pem = (key or self.key).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        return jose_jwt.encode(header, claims, RSAKey.import_key(pem), algorithms=[alg])

    def jwks(self) -> dict:
        pem = self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        jwk = RSAKey.import_key(pem).as_dict(private=False)
        return {"keys": [{**jwk, "kid": self.kid, "use": "sig", "alg": "RS256"}]}

    def access_token(
        self, sub: str, azp: str, *, exp: float | None = None, iss: str = ISSUER, sid: str = "s", typ: str = "Bearer"
    ) -> str:
        now = time.time()
        return self.sign(
            {
                "iss": iss,
                "sub": sub,
                "azp": azp,
                "typ": typ,
                "sid": sid,
                "iat": int(now),
                "exp": exp if exp is not None else now + 300,
            }
        )

    def authorize(self, url: str, sub: str, **id_claims: Any) -> tuple[str, str]:
        """The browser at Keycloak: returns (code, state) for the authorize URL the BFF redirected to.
        `id_claims` override ID-token claims (e.g. `acr`, `auth_time`)."""
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        code = secrets.token_urlsafe(8)
        self.codes[code] = {**q, "sub": sub, "sid": f"kcs-{secrets.token_hex(4)}", "claims": id_claims}
        return code, q["state"]

    def _tokens(self, client_id: str, sub: str, sid: str, nonce: str | None, extra: dict | None = None) -> dict:
        now = time.time()
        refresh = secrets.token_urlsafe(12)
        self.refresh_ok[refresh] = (sid, sub)
        id_claims = {
            "iss": ISSUER,
            "sub": sub,
            "aud": client_id,
            "azp": client_id,
            "sid": sid,
            "iat": int(now),  # NumericDate in whole seconds, as Keycloak issues it
            "exp": int(now) + 300,
            "auth_time": int(now),
            "acr": "1",
            "typ": "ID",
        }
        if nonce:
            id_claims["nonce"] = nonce
        access = self.access_token(sub, client_id, sid=sid)
        digest = hashlib.sha256(access.encode()).digest()[:16]  # at_hash as Keycloak sets it
        id_claims["at_hash"] = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        id_claims.update(extra or {})
        if self.id_kid:
            other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            id_token = self.sign(id_claims, key=other, kid=self.id_kid)
        else:
            id_token = self.sign(id_claims, alg=self.id_alg)
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": 300,
            "refresh_token": refresh,
            "refresh_expires_in": 28800,
            "id_token": id_token,
        }

    async def handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        path = request.url.path
        if request.method == "DELETE" and "/admin/realms/keyconnect/sessions/" in path:
            assert request.url.params.get("isOffline") == "true"
            assert request.headers["authorization"] == "Bearer kc-sessions-token"
            self.deleted_offline.append(path.rsplit("/", 1)[1])
            return httpx.Response(204)
        if path.endswith("/certs"):
            return httpx.Response(200, json=self.jwks())
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if path.endswith("/logout"):
            known = self.refresh_ok.get(form.get("refresh_token", ""))
            if known:
                self.ended.add(known[0])
            return httpx.Response(204)
        if path.endswith("/token") and form["grant_type"] == "client_credentials":
            ok = (form["client_id"], form["client_secret"]) == ("kc-sessions", "sessions-secret")
            return httpx.Response(200, json={"access_token": "kc-sessions-token"}) if ok else httpx.Response(401)
        if path.endswith("/token") and form["grant_type"] == "authorization_code":
            c = self.codes.pop(form["code"], None)
            challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
                .rstrip(b"=")
                .decode()
            )
            if c is None or c["code_challenge"] != challenge or c["redirect_uri"] != form["redirect_uri"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(
                200, json=self._tokens(form["client_id"], c["sub"], c["sid"], c.get("nonce"), c["claims"])
            )
        if path.endswith("/token") and form["grant_type"] == "refresh_token":
            self.refresh_calls += 1
            if self.refresh_delay:
                await asyncio.sleep(self.refresh_delay)
            token = form["refresh_token"]
            known = self.refresh_ok.get(token)
            if known is None:
                return httpx.Response(400, json={"error": "invalid_grant"})
            sid, sub = known
            if token in self.used:  # reuse detection ends the session
                self.ended.add(sid)
                return httpx.Response(400, json={"error": "invalid_grant"})
            if sid in self.ended:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.used.add(token)
            return httpx.Response(200, json=self._tokens(form["client_id"], sub, sid, None))
        return httpx.Response(404)


@pytest.fixture
def keycloak() -> FakeKeycloak:
    return FakeKeycloak()


@pytest.fixture
async def redis():
    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    yield r
    await r.aclose()


@pytest.fixture
async def rt(db, redis, keycloak, monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    s = settings_mod.load()
    oidc = OIDC(s, transport=httpx.MockTransport(keycloak.handle))
    made = runtime.Runtime(s, redis, oidc, db)
    runtime.set_runtime(made)
    yield made
    runtime.set_runtime(None)


class Clock:
    def __init__(self, redis):
        self.redis, self.offset_ms = redis, 0

    async def advance(self, seconds: float) -> None:
        self.offset_ms += int(seconds * 1000)
        await self.redis.set(OFFSET_KEY, self.offset_ms)


@pytest.fixture
def clock(redis) -> Clock:
    return Clock(redis)


@pytest.fixture
async def client(rt):
    app = create_app(web_dist="/nonexistent")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as c:
        yield c


async def add_user(
    db,
    user_id: str = "u-ana",
    group: str | None = "g-platform",
    admin: bool = False,
    enabled: bool = True,
    name: str = "Ana",
) -> str:
    async with db() as s:
        if group and await s.get(models.Group, group) is None:
            s.add(models.Group(id=group, name=group.removeprefix("g-"), path=f"/{group}"))
            await s.flush()
        s.add(
            models.User(
                id=user_id,
                username=user_id,
                email=f"{user_id}@kc.test",
                display_name=name,
                enabled=enabled,
                group_state="one" if group else "none",
                group_id=group,
                is_admin=admin,
            )
        )
        await s.commit()
    return user_id


def cookie_of(resp: httpx.Response, name: str) -> dict[str, str] | None:
    """Parsed Set-Cookie for `name`: {"value": ..., "<attr lower>": ...}."""
    for raw in resp.headers.get_list("set-cookie"):
        parts = [p.strip() for p in raw.split(";")]
        k, _, v = parts[0].partition("=")
        if k == name:
            out = {"value": v.strip('"')}
            for p in parts[1:]:
                a, _, b = p.partition("=")
                out[a.lower()] = b
            return out
    return None


async def sign_in(
    client: httpx.AsyncClient, keycloak: FakeKeycloak, sub: str = "u-ana", return_to: str = "/metrics"
) -> str:
    """Full BFF sign-in; returns the session cookie value."""
    start = await client.get("/api/web/auth/login", params={"return_to": return_to})
    login = cookie_of(start, sessions.LOGIN_COOKIE)
    assert login
    code, state = keycloak.authorize(start.headers["location"], sub)
    done = await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": state},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={login['value']}"},
    )
    assert done.status_code == 302, done.text
    sess = cookie_of(done, sessions.SESSION_COOKIE)
    assert sess
    return sess["value"]


def web(sid: str, csrf: str | None = None) -> dict[str, str]:
    h = {"cookie": f"{sessions.SESSION_COOKIE}={sid}"}
    if csrf:
        h["X-CSRF-Token"] = csrf
    return h


@pytest.fixture
def ws():
    """Helpers for websec tests (importlib mode: test modules cannot import conftest)."""
    import types

    return types.SimpleNamespace(
        ISSUER=ISSUER, ORIGIN=ORIGIN, add_user=add_user, cookie_of=cookie_of, sign_in=sign_in, web=web
    )
