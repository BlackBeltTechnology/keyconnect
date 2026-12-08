"""WP-accounts L2: server-run provider logins through Caddy with a real kc-desktop bearer, against the
fake OAuth server over TLS (`accounts_compose.yaml` overlay; skipped without it). Provider definitions
point at the fake through a higher-version `provider_definitions` row per test run (definitions are data).

Tasks 6.8, 6.9, 6.12, 6.15, 6.35, 6.43, 6.44, 6.52.
"""

import asyncio
import base64
import hashlib
import json
import subprocess
import time
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from kcstack import COMPOSE, PROXY, ROOT, wait_until
from test_sync_events import full_sync
from test_websec_bff import admin as _admin_module
from test_websec_bff import desktop_token, user  # noqa: F401  (fixture)
from test_websec_bff import group as _group_module

APP = {"X-KeyConnect-App": "1.0.0"}
FAKE_OAUTH = "https://fake-oauth:9443"
COMPOSE_A = [*COMPOSE[:-2], "-f", str(ROOT / "tests/integration/accounts_compose.yaml"), *COMPOSE[-2:]]


def _py(code: str, *args: str) -> str:
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", code, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr[-2000:]
    out = p.stdout.strip().splitlines()
    return out[-1] if out else ""


POINT_AT_FAKE = """
import asyncio, json, sys, time
from urllib.parse import urlsplit
from sqlalchemy import select, func
from keyconnect_api.accounts import definitions
from keyconnect_api.db.models import ProviderDefinition
from keyconnect_api.identity import store

def swap(v):
    if isinstance(v, str) and v.startswith("https://"):
        u = urlsplit(v)
        return sys.argv[1] + u.path + (("?" + u.query) if u.query else "")
    if isinstance(v, dict):
        return {k: swap(x) for k, x in v.items()}
    if isinstance(v, list):
        return [swap(x) for x in v]
    return v

async def main():
    async with store.sessions()() as s, s.begin():
        for pid in sys.argv[2:]:
            d = definitions.shipped()[pid]
            top = await s.scalar(select(func.max(ProviderDefinition.version)).where(ProviderDefinition.id == pid))
            body = swap(d.model_dump(by_alias=True, mode="json"))
            body["version"] = (top or 0) + 1
            if body["deployment"].get("apiBase") is None and pid == "claude":
                body["deployment"]["apiBase"] = "http://fake-provider:9000"
            definitions.parse(body)
            s.add(ProviderDefinition(id=pid, version=body["version"], family=d.family, definition=body))
    print("ok")
asyncio.run(main())
"""

DB = """
import asyncio, sys, json
from sqlalchemy import select, func
from keyconnect_api.db.models import Account, AccountCredential, AuditEvent
from keyconnect_api.identity import store

async def main():
    uid = sys.argv[1]
    async with store.sessions()() as s:
        accts = (await s.execute(select(Account).where(Account.owner_id == uid))).scalars().all()
        creds = [await s.get(AccountCredential, a.id) for a in accts]
        audits = await s.scalar(select(func.count()).select_from(AuditEvent).where(
            AuditEvent.actor == uid, AuditEvent.action.like("account.%")))
        print(json.dumps({"accounts": [str(a.id) for a in accts if a.status != "disconnected"],
                          "ciphertexts": [c.ciphertext.hex() for c in creds if c],
                          "audits": audits}))
asyncio.run(main())
"""


# websec's admin/group are module-scoped; the Keycloak admin token lasts 60 s, longer than this module
admin = pytest.fixture(_admin_module.__wrapped__)
group = pytest.fixture(_group_module.__wrapped__)


@pytest.fixture(scope="module")
def fo(stack):
    p = subprocess.run(
        [*COMPOSE_A, "port", "fake-oauth", "9443"], check=False, cwd=ROOT, capture_output=True, text=True
    )
    if p.returncode != 0 or not p.stdout.strip():
        pytest.skip("fake-oauth not running: start the stack with tests/integration/accounts_compose.yaml")
    c = httpx.Client(base_url=f"https://{p.stdout.strip().splitlines()[0]}", verify=False, timeout=30)
    _py(POINT_AT_FAKE, FAKE_OAUTH, "claude", "copilot")
    yield c
    c.close()


@pytest.fixture
def ben(fo, user):  # noqa: F811
    c = httpx.Client(base_url=PROXY, headers={**APP, "Authorization": f"Bearer {desktop_token(user)}"}, timeout=40)
    # the user's group reaches keyconnect-api through the Keycloak event SPI, or the backstop sync
    if not wait_until(lambda: (c.get("/api/app/me").json() or {}).get("group") is not None, timeout=10):
        full_sync()
    assert c.get("/api/app/me").json()["group"], "user has no group in keyconnect-api"
    fo.post("/_control/reset")
    c.uid = user["id"]  # type: ignore[attr-defined]
    yield c
    c.close()


def _db(uid: str) -> dict:
    return json.loads(_py(DB, uid))


def _approve(fo, authorize_url: str, account: str) -> str:
    return fo.post("/_control/approve", json={"authorize_url": authorize_url, "account": account}).json()[
        "redirect_url"
    ]


def _login(ben, fo, account: str) -> tuple[dict, httpx.Response]:
    st = ben.post("/api/app/logins", json={"provider_id": "claude"})
    assert st.status_code == 201, st.text
    url = _approve(fo, st.json()["authorize_url"], account)
    return st.json(), ben.post(f"/api/app/logins/{st.json()['login_id']}/redirect", json={"redirect_url": url})


def test_6_8_pkce_s256_verifier_never_sent_to_app(ben, fo):
    st, done = _login(ben, fo, f"acct-{uuid.uuid4().hex[:6]}")
    assert done.status_code == 200 and done.json()["status"] == "done", done.text
    q = {k: v[0] for k, v in parse_qs(urlsplit(st["authorize_url"]).query).items()}
    assert q["code_challenge_method"] == "S256"
    code_call = next(c for c in fo.get("/_control/calls").json() if c["kind"] == "code")
    verifier = code_call["body"]["code_verifier"]
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert digest == q["code_challenge"]
    seen = [json.dumps(st), done.text, ben.get(f"/api/app/logins/{st['login_id']}").text]
    seen.append(ben.get("/api/app/accounts").text)
    assert not [s for s in seen if verifier in s]


def test_6_9_reopen_same_url_ttl_from_start(ben, fo, clock):
    st = ben.post("/api/app/logins", json={"provider_id": "claude"}).json()
    clock.advance(9 * 60)
    again = ben.get(f"/api/app/logins/{st['login_id']}").json()
    assert again["status"] == "pending" and again["authorize_url"] == st["authorize_url"]
    clock.advance(90)
    url = _approve(fo, st["authorize_url"], "acct-late")
    r = ben.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})
    assert r.status_code >= 400 or r.json()["status"] == "expired"
    assert _db(ben.uid)["accounts"] == []
    assert not [c for c in fo.get("/_control/calls").json() if c["kind"] == "code"]


def test_6_12_same_provider_account_twice_is_generic_and_audited(ben, fo):
    acct = f"acct-{uuid.uuid4().hex[:6]}"
    assert _login(ben, fo, acct)[1].json()["status"] == "done"
    before = _db(ben.uid)
    _, again = _login(ben, fo, acct)
    body = again.json()
    msg = body.get("message") or body.get("error", {}).get("message")
    # the owner connecting their own identity again gets the named answer (subscription-accounts "Same identity
    # connected again"); another user's identity stays generic ("This account can't be connected here")
    assert msg.startswith("This Claude account") and "is already connected as 'Claude'" in msg, msg
    after = _db(ben.uid)
    assert after["accounts"] == before["accounts"] and after["audits"] == before["audits"] + 1


def test_6_15_tokens_encrypted_and_never_returned(ben, fo):
    _, done = _login(ben, fo, f"acct-{uuid.uuid4().hex[:6]}")
    aid = done.json()["account_id"]
    t = fo.get("/_control/tokens").json()
    tokens = [*t["access"], *t["refresh"]]
    assert tokens
    bodies = [
        ben.get("/api/app/accounts").text,
        ben.get(f"/api/web/accounts/{aid}").text,
        ben.patch(f"/api/app/accounts/{aid}/sharing", json={"limit_pct": 7}).text,
    ]
    for b in bodies:
        assert "sk-ant-oat" not in b and not [t for t in tokens if t in b]
    for ct in _db(ben.uid)["ciphertexts"]:
        assert not [t for t in tokens if t.encode().hex() in ct]


def test_6_35_device_code_only_user_code_reaches_app(ben, fo):
    st = ben.post("/api/app/logins", json={"provider_id": "copilot"})
    assert st.status_code == 201, st.text
    body = st.json()
    fo.post("/_control/device", json={"user_code": body["device"]["user_code"], "account": "gh-1", "pending": 3})
    seen = [st.text]

    def done() -> bool:
        r = ben.get(f"/api/app/logins/{body['login_id']}")
        seen.append(r.text)
        return r.json()["status"] == "done"

    wait_until(done, timeout=60, interval=1)
    polls = [c for c in fo.get("/_control/calls").json() if c["kind"] == "device_poll"]
    assert len(polls) >= 4
    tokens = [*fo.get("/_control/tokens").json()["github"], "tid="]
    assert not [t for t in tokens for s in seen if t in s]


def test_6_44_same_redirect_posted_twice_in_parallel(ben, fo):
    st = ben.post("/api/app/logins", json={"provider_id": "claude"}).json()
    url = _approve(fo, st["authorize_url"], f"acct-{uuid.uuid4().hex[:6]}")
    before = len(_db(ben.uid)["accounts"])

    async def both() -> list[httpx.Response]:
        async with httpx.AsyncClient(base_url=PROXY, headers=dict(ben.headers), timeout=40) as c:
            path = f"/api/app/logins/{st['login_id']}/redirect"
            return await asyncio.gather(*(c.post(path, json={"redirect_url": url}) for _ in range(2)))

    rs = asyncio.run(both())
    ok = [r for r in rs if r.status_code == 200 and r.json().get("status") == "done"]
    assert len(ok) == 1, [r.text for r in rs]
    assert len(_db(ben.uid)["accounts"]) == before + 1
    assert len([c for c in fo.get("/_control/calls").json() if c["kind"] == "code"]) == 1


def test_6_43_stalled_code_exchange_aborts_at_30_s(ben, fo):
    fo.post("/_control/script", json={"kind": "code", "answers": [], "delay_s": 35})
    st = ben.post("/api/app/logins", json={"provider_id": "claude"}).json()
    url = _approve(fo, st["authorize_url"], f"acct-{uuid.uuid4().hex[:6]}")
    t0 = time.monotonic()
    r = ben.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})
    took = time.monotonic() - t0
    fo.post("/_control/script", json={"kind": "code", "answers": [], "delay_s": 0})
    assert 29 <= took < 34, (took, r.text)
    assert r.status_code >= 400 or r.json()["status"] == "failed", r.text
    assert _db(ben.uid) == {"accounts": [], "ciphertexts": [], "audits": _db(ben.uid)["audits"]}
    assert "access_token" not in r.text and "sk-ant-oat" not in r.text


def _device(ben, fo, answers: list[str]) -> dict:
    st = ben.post("/api/app/logins", json={"provider_id": "copilot"}).json()
    fo.post("/_control/device", json={"user_code": st["device"]["user_code"], "answers": answers})
    return st


def _status(ben, st) -> dict:
    return ben.get(f"/api/app/logins/{st['login_id']}").json()


def test_6_52_slow_down_adds_5_s(ben, fo):
    st = _device(ben, fo, ["slow_down", "access_denied"])
    assert wait_until(lambda: _status(ben, st)["status"] == "denied", timeout=40, interval=1)
    polls = [c["t"] for c in fo.get("/_control/calls?raw=1").json() if c["kind"] == "device_poll"]
    assert len(polls) == 2 and polls[1] - polls[0] >= 10 - 0.5
    assert _status(ben, st)["message"] == "Sign-in was denied"


def test_6_52_expired_code_stops_polling(ben, fo, clock):
    st = _device(ben, fo, ["authorization_pending"] * 1000)
    clock.advance(901)
    assert wait_until(lambda: _status(ben, st)["status"] == "expired", timeout=20, interval=1)
    assert _status(ben, st)["message"] == "The code expired, start again"
    n = len([c for c in fo.get("/_control/calls").json() if c["kind"] == "device_poll"])
    time.sleep(12)
    assert len([c for c in fo.get("/_control/calls").json() if c["kind"] == "device_poll"]) == n
    assert _db(ben.uid)["accounts"] == []
