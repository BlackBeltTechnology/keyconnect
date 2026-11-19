"""Plugin-level faux round trip (protocol-conformance "Scripted protocol round-trip suite", E5004): the matrix's
pi-ai faux scripts (`fixtures/faux_scripts.json`, written by `tests/conformance/test_faux_guard.py`) served in
process by the fake provider app, translated by LiteLLM's SDK per client dialect (`acompletion`, `aresponses`,
`anthropic.messages`) with the plugin's callback installed. The plugin's deployment hooks change no answer, the
translated answer carries the script (`tests/conformance/faux.py` checks) and the output guard names only the item
a dialect cannot carry. No stack, no network beyond 127.0.0.1."""

import importlib.util
import json
import pathlib
import socket
import sys
import threading
import time

import httpx
import litellm
import pytest
import uvicorn
from keyconnect_plugin import gemini_code_assist as gca
from keyconnect_plugin import guard
from keyconnect_plugin.events import Dialect
from keyconnect_plugin.hooks import KeyConnectHandler

ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS = json.loads((pathlib.Path(__file__).parent / "fixtures/faux_scripts.json").read_text())["scenarios"]


def _load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


faux = _load("faux", ROOT / "tests/conformance/faux.py")
DIALECTS = {
    "openai-completions": Dialect.CHAT,
    "openai-responses": Dialect.RESPONSES,
    "anthropic-messages": Dialect.MESSAGES,
}
NATIVE = {("anthropic", "anthropic-messages"), ("responses", "openai-responses")}
FAMILIES = ("claude", "openai", "deepseek", "gemini")  # GLM and Kimi deploy as anthropic/* and openai/* (same wires)


def wire(family: str, dialect: str) -> str:
    if family == "claude":
        return "anthropic"
    if family == "gemini":
        return "gemini"
    if family == "deepseek":
        return "anthropic" if dialect == "anthropic-messages" else "chat"
    return "chat" if dialect == "openai-completions" else "responses"


@pytest.fixture(scope="module")
def fake_base():
    app = _load("fake_provider_app", ROOT / "tests/integration/fake_provider/app.py").app
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            if httpx.get(f"{base}/healthz", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield base
    server.should_exit = True
    thread.join(timeout=5)


class Recorder(KeyConnectHandler):
    """The plugin's callback; records what its deployment hooks and `log_post_api_call` saw, and whether a hook
    changed the answer."""

    def __init__(self):
        super().__init__()
        self.answers: list = []
        self.raw: list = []
        self.changed: list[str] = []

    async def async_post_call_success_deployment_hook(self, request_data, response, call_type):
        before = _dump(response)
        out = await super().async_post_call_success_deployment_hook(request_data, response, call_type)
        if out is not None or _dump(response) != before:
            self.changed.append(str(call_type))
        self.answers.append(response)
        return out

    def log_post_api_call(self, kwargs, response_obj, start_time, end_time):
        super().log_post_api_call(kwargs, response_obj, start_time, end_time)
        raw = (kwargs or {}).get("original_response")
        if isinstance(raw, str) and raw.startswith("{"):
            self.raw.append(json.loads(raw))


def _dump(obj) -> str:
    data = obj.model_dump() if hasattr(obj, "model_dump") else obj
    return json.dumps(data, default=str, sort_keys=True)


@pytest.fixture
def plugin(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(litellm, "callbacks", [rec])
    monkeypatch.setattr(gca, "transport", None)
    monkeypatch.setattr(
        litellm, "custom_provider_map", [{"provider": gca.PROVIDER, "custom_handler": gca.GeminiCodeAssist()}]
    )
    litellm.utils.custom_llm_setup()
    return rec


def params(family: str, base: str) -> dict:
    if family == "claude":
        return {"model": "anthropic/faux-model", "api_base": base, "api_key": "fake"}
    if family == "openai":
        return {"model": "openai/faux-model", "api_base": f"{base}/v1", "api_key": "fake"}
    if family == "deepseek":
        return {"model": "deepseek/faux-model", "api_base": f"{base}/v1", "api_key": "fake"}
    return {
        "model": f"{gca.PROVIDER}/faux-model",
        "custom_llm_provider": gca.PROVIDER,
        "api_base": base,
        "api_key": "ya29.fake",
        "extra_body": {"project": "proj-kc"},
    }


async def ask(dialect: str, kw: dict, tools: list[str]) -> dict:
    schema = {"type": "object", "properties": {}, "additionalProperties": True}
    if dialect == "openai-completions":
        t = [{"type": "function", "function": {"name": n, "description": n, "parameters": schema}} for n in tools]
        r = await litellm.acompletion(messages=[{"role": "user", "content": "Run."}], tools=t or None, **kw)
        return r.model_dump()
    if dialect == "openai-responses":
        t = [{"type": "function", "name": n, "description": n, "parameters": schema} for n in tools]
        r = await litellm.aresponses(input="Run.", tools=t or None, **kw)
        return r.model_dump()
    t = [{"name": n, "description": n, "input_schema": schema} for n in tools]
    r = await litellm.anthropic.messages.acreate(
        messages=[{"role": "user", "content": "Run."}], max_tokens=4096, **({"tools": t} if t else {}), **kw
    )
    return r if isinstance(r, dict) else r.model_dump()


CASES = [
    pytest.param(s, fam, dialect, id=f"{fam}-{dialect}-{s['name']}")
    for s in SCRIPTS
    for fam in FAMILIES
    for dialect in DIALECTS
    if not s["needs"] or wire(fam, dialect) in s["needs"]
    if not s["raw"] or wire(fam, dialect) in ("anthropic", "responses", "gemini")
]


@pytest.mark.parametrize("scenario, family, dialect", CASES)
async def test_faux_script_in_process(fake_base, plugin, scenario, family, dialect):
    script, w = scenario["script"], wire(family, dialect)
    httpx.post(f"{fake_base}/_reset", json={}).raise_for_status()
    rule = {"model": "*", "by_path": faux.render(script, w, "faux-model", family)}
    httpx.post(f"{fake_base}/_control", json=rule).raise_for_status()
    tools = sorted({b["name"] for b in script["content"] if b["type"] == "toolCall"})
    answer = await ask(dialect, params(family, fake_base), tools)
    sent = [r for r in httpx.get(f"{fake_base}/_requests").json() if r["path"] in faux.PATHS[w]]
    assert len(sent) == 1, [r["path"] for r in httpx.get(f"{fake_base}/_requests").json()]

    assert plugin.changed == [], "a plugin hook changed the answer"
    named = {guard.unrepresentable(a, DIALECTS[dialect]) for a in plugin.answers}
    named |= {guard.unmapped_upstream(r) for r in plugin.raw}
    named.discard(None)
    text = json.dumps(answer, default=str, ensure_ascii=False)
    if scenario["raw"]:
        item = next(b["raw"]["name"][w] for b in script["content"] if b["type"] == "raw")
        if (w, dialect) in NATIVE:
            assert item in text and not named, named
        else:
            assert named == {item}, f"guard named {named}, expected {item}"
        return
    assert not named, f"guard named {named} on a carriable answer"
    expected = faux.provider_view(script, w, family)
    got = faux.client_view(dialect, json.loads(text))
    assert faux.compare(expected, got, text, None, text) == []
