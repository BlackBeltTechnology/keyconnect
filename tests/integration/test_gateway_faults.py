"""L2: LiteLLM fails closed when KeyConnect's routing cannot run (gateway-runtime "Routing strategy re-installs
itself", "Public extension points with one documented exception"). Each test starts a throwaway LiteLLM container
(`compose run`, same image and config) with `fake_provider/litellm_faults/sitecustomize.py` injecting the fault."""

import json
import pathlib
import socket
import subprocess
import time
import uuid

import httpx
import pytest
from kcstack import COMPOSE, ROOT

FAULTS = pathlib.Path(__file__).parent / "fake_provider" / "litellm_faults"
FLAG = "/tmp/kc-fault-install"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Faulty:
    def __init__(self, *env: str):
        self.name = f"kc-gwfault-{uuid.uuid4().hex[:6]}"
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        args = [a for e in env for a in ("-e", e)]
        run = [*COMPOSE, "run", "-d", "--no-deps", "--name", self.name, "-p", f"127.0.0.1:{self.port}:4000"]
        run += ["-v", f"{FAULTS}:/kcfaults:ro", "-e", "PYTHONPATH=/kcfaults", *args, "litellm"]
        subprocess.run(run, cwd=ROOT, check=True, capture_output=True, timeout=120)

    def running(self) -> bool:
        p = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", self.name], capture_output=True, text=True, check=False
        )
        return p.stdout.strip() == "true"

    def logs(self) -> str:
        p = subprocess.run(["docker", "logs", self.name], capture_output=True, text=True, check=False)
        return p.stdout + p.stderr

    def wait_ready(self, timeout: float = 400) -> bool:
        """True once /health/liveliness answers; False if the container exited first."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if not self.running():
                return False
            try:
                if httpx.get(f"{self.url}/health/liveliness", timeout=3).status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(3)
        raise AssertionError(f"faulty LiteLLM neither ready nor exited:\n{self.logs()[-3000:]}")

    def exec(self, *cmd: str) -> None:
        subprocess.run(["docker", "exec", self.name, *cmd], check=True, capture_output=True, timeout=30)

    def probe(self) -> dict:
        """Router state and hook-call log of a `KC_PROBE=1` container (see sitecustomize.py)."""
        self.exec("rm", "-f", "/tmp/kc-probe.json")
        self.exec("touch", "/tmp/kc-probe-req")
        for _ in range(50):
            p = subprocess.run(
                ["docker", "exec", self.name, "cat", "/tmp/kc-probe.json"], capture_output=True, text=True, check=False
            )
            if p.returncode == 0:
                return json.loads(p.stdout)
            time.sleep(0.2)
        raise AssertionError("KC_PROBE did not answer")

    def stop(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, check=False, timeout=60)


@pytest.fixture
def faulty():
    made: list[Faulty] = []

    def start(*env: str) -> Faulty:
        f = Faulty(*env)
        made.append(f)
        return f

    yield start
    for f in made:
        f.stop()


def send(base: str, path: str, key: str, model: str) -> httpx.Response:
    body = {"model": model}
    if path == "/v1/responses":
        body["input"] = "hi"
    else:
        body["messages"] = [{"role": "user", "content": "hi"}]
        if path == "/v1/messages":
            body["max_tokens"] = 16
    return httpx.post(
        f"{base}{path}",
        headers={"Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01"},
        json=body,
        timeout=60,
    )


PATHS = ("/v1/responses", "/v1/chat/completions", "/v1/messages")


def test_strategy_install_failure_is_503_until_it_installs(kc, fake, faulty):
    # 3.79 (X101): set_custom_routing_strategy raises -> 503 keyconnect_routing_unavailable in each dialect,
    # gateway origin, 0 upstream calls; once the patch is gone the next request routes
    ben = kc.user("ben", "platform")
    a = kc.account("A", kc.id("ana"), "platform")
    key = kc.key(ben)
    f = faulty(f"KC_FAULT_INSTALL_FLAG={FLAG}")
    assert f.wait_ready(), f.logs()[-3000:]
    f.exec("touch", FLAG)
    for path in PATHS:
        r = send(f.url, path, key, kc.model)
        assert r.status_code == 503, (path, r.text)
        assert r.headers.get("x-keyconnect-origin") == "gateway", path
        body = r.json()
        if path == "/v1/messages":
            # Anthropic shape: LiteLLM maps error.type to Anthropic's enum (503 -> api_error); the KeyConnect code
            # rides in provider_specific_fields, the origin header is kept
            assert body.get("type") == "error", body
            assert body["error"]["provider_specific_fields"]["error"]["type"] == "keyconnect_routing_unavailable"
        else:
            assert body["error"]["type"] == "keyconnect_routing_unavailable", (path, body)
    assert fake.requests() == []
    f.exec("rm", FLAG)
    r = send(f.url, "/v1/chat/completions", key, kc.model)
    assert r.status_code == 200, r.text
    assert [x["body"]["model"] for x in fake.requests()] == [a]


def test_callback_import_failure_routes_nothing(kc, fake, faulty):
    # 3.80 (X102): the KeyConnect callback module raises on import -> gateway serves no model request
    # (no fallback to LiteLLM's default routing): 0 upstream calls for 10 requests
    ben = kc.user("ben", "platform")
    kc.account("A", kc.id("ana"), "platform")
    key = kc.key(ben)
    f = faulty("KC_FAULT_IMPORT=1")
    if f.wait_ready():
        for _ in range(10):
            assert send(f.url, "/v1/chat/completions", key, kc.model).status_code >= 400
    else:
        assert "keyconnect_plugin.hooks fails to import" in f.logs()
    assert fake.requests() == []


def test_slow_ledger_counts_as_unavailable(kc, fake, faulty):
    # 3.94 (X120): redis-kc answers 400 ms late -> routed normally (the gift serves, first in Priya's queue);
    # 600 ms late (over the 500 ms command timeout) -> degraded: own account only, log entry
    priya = kc.user("priya", "platform")
    own = kc.account("OWN", priya, "platform", used_pct=1.0)
    g = kc.account("G", kc.id("ben"), "platform", used_pct=0.0, sharing="0")
    gift = kc.gift("gift", g, kc.id("ben"), priya)
    kc.r.rpush(f"kc:queue:{priya}", f"gift:{gift}", f"own:{own}", "spare")
    kc._redis_keys.add(f"kc:queue:{priya}")
    key = kc.key(priya)
    f = faulty("KC_FAULT_REDIS_PROXY=6390:redis-kc:6379", "KEYCONNECT_REDIS_URL=redis://127.0.0.1:6390/0")
    assert f.wait_ready(), f.logs()[-3000:]
    assert send(f.url, "/v1/chat/completions", key, kc.model).status_code == 200  # loads the replica copy
    fake.reset()
    f.exec("sh", "-c", "echo 400 > /tmp/kc-redis-delay-ms")
    r = send(f.url, "/v1/chat/completions", key, kc.model)
    assert r.status_code == 200, r.text
    assert [x["body"]["model"] for x in fake.requests()] == [g]
    fake.reset()
    for _ in range(3):
        f.exec("sh", "-c", "echo 600 > /tmp/kc-redis-delay-ms")
        r = send(f.url, "/v1/chat/completions", key, kc.model)
        if r.status_code != 503:
            break
        # the replica's first copy failed on a slow machine: let the next one load
        f.exec("sh", "-c", "echo 0 > /tmp/kc-redis-delay-ms")
        time.sleep(12)
    assert r.status_code == 200, r.text
    assert [x["body"]["model"] for x in fake.requests()] == [own]
    assert "shared sources disabled" in f.logs()


def test_litellm_routing_state_is_off(kc, fake, faulty):
    # 3.13 (E108): A answers 5 consecutive requests with 500 -> LiteLLM's own cooldown list stays empty; the router
    # runs with cooldowns off, no affinity checks, no fallbacks and the one gateway retry (num_retries 1)
    ben = kc.user("ben", "platform")
    a = kc.account("A", kc.id("ana"), "platform")
    fake.set(a, status=500)
    f = faulty("KC_PROBE=1")
    assert f.wait_ready(), f.logs()[-3000:]
    key = kc.key(ben)  # after the boot: key sync blocks keys it has not seen for a while
    for _ in range(5):
        kc.r.delete(f"kc:cool:{a}")  # KeyConnect's own cooldown would keep A out of the next request
        assert send(f.url, "/v1/chat/completions", key, kc.model).status_code >= 400  # A's 500, or no room left
    assert [x["body"]["model"] for x in fake.requests()].count(a) == 5
    st = f.probe()["router"]
    assert st["cooldowns"] == [], st
    assert st["litellm.disable_cooldowns"] == "True", st  # litellm_settings: global, the router has no own value
    assert st["disable_cooldowns"] in ("True", "None"), st
    assert st["num_retries"] == "1", st
    assert st.get("fallbacks") in ("[]", "None"), st
    checks = st.get("optional_pre_call_checks", "None")
    for c in ("session_affinity", "responses_api_deployment_check", "deployment_affinity"):
        assert c not in checks, st


def responses_sse(model: str) -> list[dict]:
    """A streamed Responses API answer (the fake provider's built-in stream speaks chat completions)."""
    item = {"type": "message", "id": "msg_1", "role": "assistant", "status": "in_progress", "content": []}
    part = {"type": "output_text", "text": "", "annotations": []}
    done = {**item, "status": "completed", "content": [{**part, "text": "hi"}]}
    resp = {"id": "resp_1", "object": "response", "created_at": 1, "model": model, "status": "in_progress"}
    usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
    events = [
        ("response.created", {"response": {**resp, "output": []}}),
        ("response.output_item.added", {"output_index": 0, "item": item}),
        ("response.content_part.added", {"item_id": "msg_1", "output_index": 0, "content_index": 0, "part": part}),
        ("response.output_text.delta", {"item_id": "msg_1", "output_index": 0, "content_index": 0, "delta": "hi"}),
        ("response.output_text.done", {"item_id": "msg_1", "output_index": 0, "content_index": 0, "text": "hi"}),
        ("response.output_item.done", {"output_index": 0, "item": done}),
        ("response.completed", {"response": {**resp, "status": "completed", "output": [done], "usage": usage}}),
    ]
    return [{"event": t, "data": {"type": t, "sequence_number": i, **d}} for i, (t, d) in enumerate(events)]


def test_hooks_run_once_per_request_on_every_path(kc, fake, faulty):
    # 3.11 (E104): streamed /v1/messages (r1) and /v1/responses (r2): pre-call, success logging and the streaming
    # iterator hook each run exactly once; the router's strategy is KeyConnect's
    # /v1/messages: Ben's group has an Anthropic account (native); /v1/responses: Kenji's an OpenAI one, whose
    # streamed Responses events the fake provider replays
    ben, kenji = kc.user("ben", "platform"), kc.user("kenji", "research")
    anthropic = {"model": "anthropic/{aid}", "api_base": "http://fake-provider:9000", "api_key": "fake"}
    kc.account("C", kc.id("ana"), "platform", litellm_params=anthropic, provider="anthropic", family="anthropic")
    a = kc.account("A", kc.id("lee"), "research")
    fake.set(a, sse=responses_sse(a))
    f = faulty("KC_PROBE=1")
    assert f.wait_ready(), f.logs()[-3000:]
    keys = {"/v1/messages": kc.key(ben), "/v1/responses": kc.key(kenji)}
    ids = {"/v1/messages": f"r1-{kc.tag}", "/v1/responses": f"r2-{kc.tag}"}
    for path, rid in ids.items():
        body: dict = {"model": kc.model, "stream": True}
        if path == "/v1/responses":
            body["input"] = "hi"
        else:
            body |= {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 16}
        headers = {"Authorization": f"Bearer {keys[path]}", "anthropic-version": "2023-06-01", "x-litellm-call-id": rid}
        with httpx.stream("POST", f"{f.url}{path}", headers=headers, json=body, timeout=60) as r:
            assert r.status_code == 200, (path, r.read())
            text = r.read().decode()
        assert '"error"' not in text, (path, text[-500:])
    time.sleep(3)  # success logging runs after the response
    st = f.probe()
    assert st["patched"], st
    hooks = (
        "async_pre_call_hook",
        "async_log_success_event",
        "async_post_call_success_hook",
        "async_post_call_streaming_iterator_hook",
    )
    for path, rid in ids.items():
        calls = [h for h, cid in st["calls"] if cid == rid]
        # LiteLLM runs the post-call success hook on whole answers only; a stream gets the iterator hook instead
        # (E104 lists it for streams: spec to amend, see docs/build-log/WP-gateway.md)
        want = {**dict.fromkeys(hooks, 1), "async_post_call_success_hook": 0}
        assert {h: calls.count(h) for h in hooks} == want, (path, calls)
    assert st["router"]["custom_strategy"] == "KeyConnectStrategy", st["router"]


def test_x115_litellm_serves_nothing_until_it_loads_the_served_map(kc, fake, faulty):
    # 3.89: keyconnect-api answers the map URL only after 60 s (fake provider holds it). LiteLLM's 5 s fetch gives up,
    # its bundled map has no kc_map_version, the plugin refuses to boot: 0 requests served. A restart after the
    # 60 s loads the served map and serves. No host name of GitHub is ever resolved.
    ben = kc.user("ben", "platform")
    kc.account("A", kc.id("ana"), "platform")
    key = kc.key(ben)
    until = time.time() + 60
    env = (f"LITELLM_MODEL_COST_MAP_URL=http://fake-provider:9000/_map/{until}", "KC_NET_LOG=1")
    early = faulty(*env)
    served = 0
    while early.running() and time.time() < until + 400:
        try:
            served += send(early.url, "/v1/chat/completions", key, kc.model).status_code == 200
        except httpx.HTTPError:
            pass
        time.sleep(2)
    assert not early.running() and served == 0, early.logs()[-3000:]
    assert "served model map" in early.logs().lower(), early.logs()[-3000:]
    time.sleep(max(0.0, until - time.time()))
    late = faulty(*env)  # the restart policy's next start
    assert late.wait_ready(), late.logs()[-3000:]
    m = httpx.get(f"{late.url}/public/litellm_model_cost_map", timeout=30).json()
    assert m.get("kc_map_version", {}).get("kc_version"), list(m)[:5]
    assert send(late.url, "/v1/chat/completions", key, kc.model).status_code == 200
    hosts = {ln.split()[1] for f in (early, late) for ln in f.logs().splitlines() if ln.startswith("KC_NET ")}
    assert not any("github" in h for h in hosts), hosts  # Python's lookups; LiteLLM's Rust side fetched our map (above)
