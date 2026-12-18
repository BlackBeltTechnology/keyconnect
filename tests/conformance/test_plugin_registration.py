"""LiteLLM bump keeps the KeyConnect plugin (admin-plugin "LiteLLM bump keeps the plugin", "Admin site opens in
KeyConnect the first time"; tasks 6.5, design D7/D8/D14): LiteLLM lists the `keyconnect` plugin, issues a claim for
it that decrypts with keyconnect-api's derived key (keyconnect-api holds no salt key), sends the admin host's `/` to
KeyConnect's start page, and its UI still keeps the workspace in `localStorage["litellm_plugin_mode"]`.
Fails on a LiteLLM update that drops any of these, on a config without the plugin entry, or on a salt key that does
not match keyconnect-api's key."""

import json
import re
import subprocess
import time

import httpx
from cryptography.fernet import Fernet
from kcstack import LITELLM, PROJECT, ROOT


def api_env(name: str) -> str:
    slot = PROJECT.rsplit("-s", 1)[-1]
    out = subprocess.run(
        [str(ROOT / "ops/test-stack.sh"), slot, "exec", "-T", "keyconnect-api", "printenv", name],
        check=False,  # printenv exits 1 for an unset name (asserted below)
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    return out.stdout.strip()


def test_litellm_lists_the_plugin_and_its_claim_decrypts_with_the_derived_key(litellm_admin):
    plugins = litellm_admin["a"].get("/api/plugins").json()
    (kc,) = [p for p in plugins if p["name"] == "keyconnect"]
    assert kc["display_name"] == "KeyConnect" and kc["url"].endswith("/kc-plugin")
    claim = (
        litellm_admin["a"].get("/api/plugins/auth-token", params={"plugin_name": "keyconnect"}).json()["session_claim"]
    )
    key = api_env("KC_PLUGIN_AUTH_KEY")
    assert key, "keyconnect-api has no KC_PLUGIN_AUTH_KEY"
    body = json.loads(Fernet(key.encode()).decrypt(claim.encode()))
    assert body["plugin"] == "keyconnect" and body["user_id"] and float(body["exp"]) > time.time()
    assert api_env("LITELLM_SALT_KEY") == ""  # the salt key stays in LiteLLM


def test_first_visit_goes_to_the_keyconnect_start_page():
    r = httpx.get(f"{LITELLM['a']}/", follow_redirects=False, timeout=15)
    assert r.status_code in (302, 303, 307, 308) and r.headers["location"].endswith("/kc-plugin/start")


def test_litellm_ui_still_keeps_the_workspace_in_litellm_plugin_mode():
    """D14 relies on LiteLLM's own key; a rename must fail the LiteLLM update pull request. The switcher sits in a
    lazily loaded chunk: walk the chunks the page and its chunks name (breadth first, bounded)."""
    base = f"{LITELLM['a']}/ui/"
    seen: set[str] = set()
    queue = sorted(set(re.findall(r"_next/static/chunks/[\w.-]+\.js", httpx.get(base, timeout=15).text)))
    assert queue
    found = False
    while queue and len(seen) < 600 and not found:
        c = queue.pop(0)
        if c in seen:
            continue
        seen.add(c)
        text = httpx.get(base + c, timeout=15).text
        found = "litellm_plugin_mode" in text
        queue += [n for n in re.findall(r"static/chunks/[\w.-]+\.js", text) if f"_next/{n}" not in seen]
        queue = [q if q.startswith("_next/") else f"_next/{q}" for q in queue]
    assert found, "LiteLLM's UI no longer reads localStorage['litellm_plugin_mode'] (design D14)"
