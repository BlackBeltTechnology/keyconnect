"""Stack L3 setup for group-admin-stack.spec.ts (group-admins-and-admin-plugin 5.3/6.14, stream F): a group where Ben
and Carol share a DeepSeek key each (pointed at the fake provider), Bob has no account and an API key, and Ana is the
group admin. Prints one JSON line for the spec. Needs the accounts overlay (tests/integration/accounts_compose.yaml).
Run by the spec: `uv run python tests/e2e/stack_order_world.py` with the slot's env."""

import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests/integration"), str(ROOT / "tests/support")]

import httpx  # noqa: E402
import kcmembership as members  # noqa: E402
from kcfixtures import _env  # noqa: E402
from kcstack import LITELLM, PROXY  # noqa: E402
from test_accounts_logins import APP, _py  # noqa: E402
from test_accounts_reasoning import FAKE, POINT  # noqa: E402
from test_group_admin_l2 import _person  # noqa: E402
from test_sync_events import admin_client  # noqa: E402
from test_websec_bff import desktop_token  # noqa: E402


def main() -> None:
    env = _env()
    admin = admin_client(env)
    assert _py(POINT, "https://unused.invalid", f"deepseek={FAKE}/v1").strip() == "ok"
    tag = uuid.uuid4().hex[:6]
    name = f"order-{tag}"
    gid = members.group(name)
    ana = _person(admin, gid, "Ana")
    members.grant(ana["uid"], members.GROUP_ADMIN)
    owners = {}
    for first in ("Ben", "Carol"):
        p = _person(admin, gid, first)
        with httpx.Client(
            base_url=PROXY, headers={**APP, "Authorization": f"Bearer {desktop_token(p)}"}, timeout=40
        ) as app:
            secret = f"sk-{first.lower()}-{uuid.uuid4().hex[:8]}"
            body = {
                "provider_id": "deepseek",
                "api_key": secret,
                "weekly_budget_usd": 50,
                "label": f"{first}'s DeepSeek",
            }
            r = app.post("/api/app/accounts", json=body)
            assert r.status_code == 201, r.text
            s = app.put(f"/api/app/accounts/{r.json()['id']}/sharing", json={"sharing_enabled": True, "limit_pct": 50})
            assert s.status_code == 200, s.text
        owners[first] = {"uid": p["uid"], "secret": secret, "label": f"{first}'s DeepSeek"}
    bob = _person(admin, gid, "Bob")
    master = env["LITELLM_MASTER_KEY"]
    k = httpx.post(
        f"{LITELLM['a']}/key/generate",
        headers={"Authorization": f"Bearer {master}"},
        json={"metadata": {"kc_user": bob["uid"]}},
        timeout=30,
    )
    k.raise_for_status()
    out = {
        "group": name,
        "ana": {"username": ana["username"], "password": ana["password"]},
        "bob": {"uid": bob["uid"], "key": k.json()["key"]},
        "owners": owners,
        "litellm": LITELLM["a"],
    }
    print(json.dumps(out))


if __name__ == "__main__":
    main()
