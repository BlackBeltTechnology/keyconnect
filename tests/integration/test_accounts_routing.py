# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""WP-accounts L2: a connected account is private and routable through the gateway with no restart
(subscription-accounts "Connected account is private and routable"). Accounts overlay (`accounts_compose.yaml`):
the Claude definition points at the fake OAuth server and its api_base at the fake provider.

Task 6.13.
"""

import json
import uuid

import httpx
import pytest
from kcstack import LITELLM
from test_accounts_identity import priya  # noqa: F401  (fixture)
from test_accounts_logins import _login, _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_websec_bff import user  # noqa: F401  (fixture)

TOKEN = """
import asyncio, sys, uuid, json
from keyconnect_api.accounts import service
from keyconnect_api.db.models import AccountCredential
async def main():
    deps = service.get()
    async with deps.sessions() as s:
        c = await s.get(AccountCredential, uuid.UUID(sys.argv[1]))
    print(deps.ring.open_json(c.ciphertext, c.key_id)["access"])
asyncio.run(main())
"""


@pytest.fixture
def keys(litellm_admin):
    made: list[str] = []

    def make(uid: str) -> str:
        r = litellm_admin["a"].post("/key/generate", json={"metadata": {"kc_user": uid}})
        r.raise_for_status()
        made.append(r.json()["key"])
        return made[-1]

    yield make
    if made:
        litellm_admin["a"].post("/key/delete", json={"keys": made})


def _send(key: str) -> httpx.Response:
    return httpx.post(
        f"{LITELLM['a']}/v1/messages",
        headers={"Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01"},
        json={
            "model": "anthropic/claude-sonnet-4-5",
            "max_tokens": 16,
            "messages": [{"role": "user", "content": f"hi {uuid.uuid4().hex[:6]}"}],
        },
        timeout=60,
    )


def _on(fake, token: str) -> list[dict]:
    return [r for r in fake.requests() if token in json.dumps(r.get("headers", {}))]


def test_6_13_new_account_private_and_routable(ben, priya, fo, fake, keys):
    _, done = _login(ben, fo, f"acct-{uuid.uuid4().hex[:6]}")
    assert done.json()["status"] == "done", done.text
    token = _py(TOKEN, done.json()["account_id"]).strip()
    r = _send(keys(ben.uid))
    assert r.status_code == 200, r.text
    assert len(_on(fake, token)) == 1  # served by the new account, no restart
    _send(keys(priya.uid))  # sharing off: Priya has only the group's spare tokens
    assert len(_on(fake, token)) == 1
