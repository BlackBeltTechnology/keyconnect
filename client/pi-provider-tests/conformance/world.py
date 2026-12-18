"""Bridge from the Node conformance leg (test/conformance) to the KeyConnect test world.

The leg drives the pi package on its own pinned pi; the stack state it needs (users, keys, accounts whose
deployments point at the fake provider, scripted upstream answers, the chat completions families file) is what
tests/conformance already builds with `KcWorld`/`Fake` and `test_families.py`, so this process reuses them instead of
rebuilding them in TypeScript. One JSON object per line on stdin, one answer per line on stdout:

    {"op": "family", "name": "kimi", "dialect": "chat", "prefix": true}  ->  {"ok": true, "key": ..., "model": ...}

Run from the repository root under `uv run python` with the slot's environment exported
(`eval "$(ops/test-stack.sh env N)"`). Everything it created is removed on `close` (and at exit).
"""

import atexit
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
for sub in ("tests/integration", "tests/support", "tests/conformance"):
    sys.path.insert(0, str(ROOT / sub))

import httpx  # noqa: E402
import kcfixtures  # noqa: E402
import test_families as tf  # noqa: E402
import test_signatures as ts  # noqa: E402
from kcstack import COMPOSE, LITELLM, PROXY  # noqa: E402
from streams import chat_sse, claude_sse  # noqa: E402
from test_passthrough import claude, fake_text_answer, upstream  # noqa: E402

FAMILIES_FILE = "/usr/share/keyconnect/chat-completions-families.json"
# serving provider prefix of each conformance family (server/api/.../catalog/conformance_families.py)
PREFIX = {
    "claude": "anthropic",
    "openai": "openai",
    "gemini": "google",
    "deepseek": "deepseek",
    "kimi": "moonshotai",
    "glm": "zai",
}

fake = kcfixtures.Fake()
admin = httpx.Client(
    base_url=LITELLM["a"], headers={"Authorization": f"Bearer {kcfixtures._env()['LITELLM_MASTER_KEY']}"}, timeout=30
)
worlds: list[kcfixtures.KcWorld] = []
saved_file: list[str | None] = []


def api(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [COMPOSE[0], *COMPOSE[1:], "exec", "-T", "-u", "root", "keyconnect-api", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        input=stdin,
        check=False,
    )


def write_families(names: list[str]) -> None:
    if not saved_file:
        cur = api("cat", FAMILIES_FILE)
        saved_file.append(cur.stdout if cur.returncode == 0 else None)
    code = f'import json, sys; open("{FAMILIES_FILE}", "w").write(json.dumps(sys.argv[1:]) + "\\n")'
    out = api("/venv/bin/python", "-c", code, *names)
    assert out.returncode == 0, out.stderr


def restore_families() -> None:
    if saved_file and saved_file[0] is not None:
        code = f'import sys; open("{FAMILIES_FILE}", "w").write(sys.stdin.read())'
        api("/venv/bin/python", "-c", code, stdin=saved_file[0])
    saved_file.clear()


def close() -> None:
    for w in worlds:
        try:
            w.close()
        except Exception:  # noqa: BLE001 - best effort cleanup
            pass
    worlds.clear()
    try:
        restore_families()
    except Exception:  # noqa: BLE001
        pass
    try:
        fake.reset()
    except Exception:  # noqa: BLE001
        pass


atexit.register(close)


def new_world(prefix: str | None) -> kcfixtures.KcWorld:
    kc = kcfixtures.KcWorld(admin)
    if prefix:
        kc.model = f"{prefix}/{kc.model}"
    worlds.append(kc)
    return kc


def chat_first(name: str, up: str) -> list[dict] | None:
    """Turn-1 upstream stream of a family reached over chat completions (what the family's provider sends)."""
    if name in ("claude", "glm"):
        return claude_sse([ts.THINKING[0], ts.TOOL_USE])
    if name == "gemini":
        return None
    return chat_sse(up, reasoning="I should look it up.", call=tf.CALL)


def chat_second(name: str, up: str) -> list[dict] | None:
    if name in ("claude", "glm"):
        return claude_sse([{"type": "text", "text": "done"}], stop="end_turn")
    if name == "gemini":
        return None
    return chat_sse(up, text="done")


def do_family(a: dict) -> dict:
    name, dialect = a["name"], a.get("dialect", "responses")
    kc = new_world(PREFIX[name] if a.get("prefix") else None)
    ben = kc.user("ben", "platform")
    up, first = tf.FAMILIES[name](kc, fake)  # `up`: the upstream model the fake keys its scripts by
    if dialect == "chat":
        first = chat_first(name, up)
    if first is not None:
        fake.set(up, sse=first)
    return {"key": kc.key(ben), "model": kc.model, "upstream": up, "name": name, "dialect": dialect}


def do_second(a: dict) -> dict:
    name, up = a["name"], a["upstream"]
    stream = chat_second(name, up) if a.get("dialect") == "chat" else tf.text_stream(name, up)
    fake.set(up, sse=stream)
    return {}


def do_claude_signatures(a: dict) -> dict:
    kc = new_world(a.get("prefix"))
    ben = kc.user("ben", "platform")
    c = claude(kc)
    blocks = [*ts.THINKING, ts.TOOL_USE]
    fake.set(c, sse=claude_sse(blocks), body=ts.claude_answer(blocks), times=1)
    return {"key": kc.key(ben), "model": kc.model, "upstream": c, "signatures": ts.SIGS}


def do_claude_live(a: dict) -> dict:
    """A real Claude account (OAuth token from KC_LIVE_CLAUDE_OAT, read here so it never crosses the pipe)."""
    kc = new_world(None)
    ben = kc.user("ben", "platform")
    kc.account(
        "C",
        kc.id("ana"),
        "platform",
        family="anthropic",
        provider="anthropic",
        litellm_params={"model": "anthropic/claude-sonnet-4-5", "api_key": os.environ["KC_LIVE_CLAUDE_OAT"]},
    )
    return {"key": kc.key(ben), "model": kc.model, "tag": kc.tag}


def do_claude_text(a: dict) -> dict:
    fake.set(a["upstream"], body=fake_text_answer())
    return {}


def do_sent_thinking(a: dict) -> dict:
    return {"blocks": ts.sent_thinking(fake)}


def do_requests(a: dict) -> dict:
    log = fake.requests()
    return {"requests": [{"path": r.get("path"), "body": r.get("body")} for r in log[-int(a.get("last", 4)) :]]}


def do_approve_device(a: dict) -> dict:
    """The person's side of a device sign-in (group-admins-and-admin-plugin 9.7): a new member of a new group signs in
    to the web client and approves the typed code (or denies it with `deny`)."""
    import uuid

    import kcmembership as members
    from kcstack import KEYCLOAK_ADMIN
    from test_websec_bff import Browser, reset_signin_limit

    env = kcfixtures._env()
    tok = httpx.post(
        f"{KEYCLOAK_ADMIN}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": env.get("KC_BOOTSTRAP_ADMIN_USERNAME", "bootstrap-admin"),
            "password": env["KC_BOOTSTRAP_ADMIN_PASSWORD"],
        },
    ).json()["access_token"]
    name, password = f"pi-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
    made = httpx.post(
        f"{KEYCLOAK_ADMIN}/admin/realms/keyconnect/users",
        headers={"Authorization": f"Bearer {tok}"},
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@test.invalid",
            "emailVerified": True,
            "firstName": "Pi",
            "lastName": "Device",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    )
    made.raise_for_status()
    uid = made.headers["Location"].rsplit("/", 1)[1]
    members.join(uid, members.group(f"pi-{uid[:6]}"))
    reset_signin_limit()
    b = Browser()
    b.sign_in(name, password)
    h = {"X-CSRF-Token": b.csrf()}
    seen = b.post("/api/web/device/lookup", json={"user_code": a["user_code"]}, headers=h)
    seen.raise_for_status()
    answer = "deny" if a.get("deny") else "approve"
    b.post(f"/api/web/device/{answer}", json={"user_code": a["user_code"]}, headers=h).raise_for_status()
    browsers[:] = [b]
    return {"name": seen.json()["name"], "answer": answer}


browsers: list = []  # the last approving person's web client (device_keys)


def do_device_keys(a: dict) -> dict:
    """The key names on the last approving person's API access page."""
    return {"keys": [k["name"] for k in browsers[-1].get("/api/web/keys").json()]}


def do_reset(a: dict) -> dict:
    fake.reset()
    return {}


OPS = {
    "family": do_family,
    "second": do_second,
    "claude_signatures": do_claude_signatures,
    "claude_text": do_claude_text,
    "claude_live": do_claude_live,
    "sent_thinking": do_sent_thinking,
    "requests": do_requests,
    "reset": do_reset,
    "approve_device": do_approve_device,
    "device_keys": do_device_keys,
    "families_file": lambda a: (write_families(a["names"]), {})[1],
    "restore_families": lambda a: (restore_families(), {})[1],
    "info": lambda a: {"proxy": PROXY},
    "close": lambda a: (close(), {})[1],
}


def main() -> None:
    fake.reset()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        try:
            out = {"ok": True, **OPS[msg["op"]](msg)}
        except Exception as e:  # noqa: BLE001 - reported to the caller
            out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
        if msg["op"] == "close":
            break


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
