"""L1: LiteLLM's /v1/messages handler must never strip thinking blocks and re-send (D2, conformance 4.10)."""

import http.server
import json
import threading

import httpx
import litellm
import pytest
from keyconnect_plugin import thinking_guard
from litellm.llms.base_llm.anthropic_messages.transformation import BaseAnthropicMessagesConfig


def err(text: str, status: int = 400) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return httpx.HTTPStatusError("x", request=req, response=httpx.Response(status, text=text, request=req))


class Cfg(BaseAnthropicMessagesConfig):  # abstract members are not used by the retry decision
    pass


Cfg.__abstractmethods__ = frozenset()


def test_installed_on_import_of_the_hooks():
    import keyconnect_plugin.hooks  # noqa: F401

    assert thinking_guard.installed()


def test_invalid_thinking_signature_is_not_retried():
    thinking_guard.install()
    for text in (
        "messages.1.content.0: Invalid `signature` in `thinking` block",
        "messages.1.content.0.thinking: each thinking block must contain thinking",
        "messages.1.content.0: Invalid `signature` in `thinking` block. The block is bound to a different "
        "conversation.",
        "messages.1.content.0.type: Expected `thinking` or `redacted_thinking`, but found `text`. When `thinking` is "
        "enabled, a final `assistant` message must start with a thinking block",
    ):
        assert Cfg().should_retry_anthropic_messages_on_http_error(err(text), {}, {}) is False


def test_further_arguments_reach_litellm(monkeypatch):
    seen = []
    monkeypatch.setattr(thinking_guard, "ORIGINAL", lambda *a, **kw: seen.append((a[2:], kw)) or True)
    thinking_guard.install()
    cfg = Cfg()
    assert cfg.should_retry_anthropic_messages_on_http_error(err("other"), {}, {"a": 1}, caller_messages=("m",)) is True
    assert seen == [(({}, {"a": 1}), {"caller_messages": ("m",)})]


def test_other_retry_reasons_keep_litellm_behaviour():
    thinking_guard.install()
    body = {"tools": [{"name": "t", "strict": True, "input_schema": {"type": "object"}}]}
    assert Cfg().should_retry_anthropic_messages_on_http_error(
        err("Too many strict tools (30)"), {"drop_params": True}, body
    ) is thinking_guard.ORIGINAL(Cfg(), err("Too many strict tools (30)"), {"drop_params": True}, body)
    thinking_guard.install()  # idempotent
    assert thinking_guard.installed()


def test_signature_guard_installed_by_the_hooks_import():
    from keyconnect_plugin import signature_guard

    assert signature_guard.installed()


# ---- adjacent thinking blocks of a text answer (gateway-runtime "Every thinking block of an earlier answer goes back")
NARRATION = "EjBra2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra0IJbmFycmF0aW9u"  # field 8 = "narration"
SIG = "EqQBCkgIBhABGAIiQ4b0wnS9ybNBsIILrM9By3308NyLX9enxzuBEyRt+UFfhvTCdL3Js0Gwggusz0HLffTw3Itf16fHO4ETJG35QV+G9MJ0v"
WEB = {"type": "web_search"}


def think(text, signature=SIG):
    return {"type": "thinking", "thinking": text, "signature": signature}


REDACTED = {"type": "redacted_thinking", "data": "EmwKAhgBEgy3va3pzix/LafPsn4aDFIT2Xlxh0L5L8rLVyIw" + "x" * 40}
TEXT, MORE = {"type": "text", "text": "ok"}, {"type": "text", "text": "mid"}
TOOL = {"type": "tool_use", "id": "toolu_1", "name": "f", "input": {}}


@pytest.fixture
def claude():
    """A provider that answers `reply` and records requests."""
    state = {"sent": [], "reply": []}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            state["sent"].append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            stop = "tool_use" if TOOL in state["reply"] else "end_turn"
            usage = {"input_tokens": 1, "output_tokens": 1}
            body = {"id": "msg_1", "type": "message", "role": "assistant", "model": "m", "content": state["reply"]}
            raw = json.dumps({**body, "stop_reason": stop, "usage": usage}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{srv.server_port}"
    yield state
    srv.shutdown()


async def _replay(claude, blocks, tools=()):
    kw = {"model": "anthropic/claude-opus-5-6", "api_base": claude["url"], "api_key": "k", "store": False}
    kw |= {"include": ["reasoning.encrypted_content"], "reasoning": {"effort": "medium"}, "tools": list(tools)}
    claude["reply"] = blocks
    user = {"role": "user", "content": "q"}
    thinking_guard.note_request(kw)
    first = await litellm.aresponses(input=[user], **kw)
    out = [o if isinstance(o, dict) else o.model_dump(exclude_none=True) for o in first.output]
    follow = {"type": "function_call_output", "call_id": "toolu_1", "output": "1"} if TOOL in blocks else user
    await litellm.aresponses(input=[user, *out, follow], **kw)
    return out, next(m for m in claude["sent"][-1]["messages"] if m["role"] == "assistant")["content"]


F = {"type": "function", "name": "f", "description": "d", "parameters": {"type": "object", "properties": {}}}


@pytest.mark.parametrize(
    "blocks, tools",
    [
        ([think("a"), TEXT], []),
        ([think("a"), think("n", NARRATION), TEXT], []),
        ([think("a"), think("n", NARRATION), TEXT], [WEB]),
        ([think("a"), think("b", SIG[:-1] + "w"), TEXT], []),
        ([think("a"), think("b", SIG[:-1] + "w"), think("c", SIG[:-1] + "x"), TEXT], [F]),
        ([REDACTED, think("b"), TEXT], []),
        ([think("a"), MORE, think("b", SIG[:-1] + "w"), TEXT], []),
        ([think("a"), think("b", SIG[:-1] + "w"), TOOL], [F]),
        ([think("a"), think("b", SIG[:-1] + "w"), TEXT, TOOL], [F]),
        ([think("a"), think("n", NARRATION), TEXT, TOOL], [F, WEB]),
    ],
)
async def test_every_thinking_block_goes_back_in_place(claude, blocks, tools):
    thinking_guard.install()
    _, sent = await _replay(claude, blocks, tools)
    plain = [{k: v for k, v in b.items() if k in ("type", "thinking", "signature", "data", "text", "id")} for b in sent]
    want = [
        {k: v for k, v in b.items() if k in ("type", "thinking", "signature", "data", "text", "id")} for b in blocks
    ]
    assert plain == want


async def test_blocks_around_a_hidden_server_step_keep_litellms_rule(claude):
    # a web search may lie between them: Claude refuses them side by side
    thinking_guard.install()
    _, sent = await _replay(claude, [think("a"), think("b", SIG[:-1] + "w"), TEXT], [WEB])
    assert [b["type"] for b in sent].count("thinking") < 2


async def test_built_answers_do_not_change(claude, monkeypatch):
    thinking_guard.install()
    blocks = [think("a"), think("b", SIG[:-1] + "w"), {"type": "text", "text": ""}]
    with_guard, _ = await _replay(claude, blocks)
    monkeypatch.setattr(thinking_guard.bridge(), thinking_guard.SPLIT, thinking_guard.ORIGINAL_SPLIT)
    without, _ = await _replay(claude, blocks)
    assert [o["type"] for o in with_guard] == [o["type"] for o in without]


@pytest.mark.parametrize("stream", [False, True])
async def test_a_refused_signature_is_never_sent_again_without_thinking(monkeypatch, stream):
    sent = []

    async def send(self, request, **_):
        sent.append(json.loads(await request.aread()))
        text = "messages.1.content.0: Invalid `signature` in `thinking` block"
        error = {"type": "error", "error": {"type": "invalid_request_error", "message": text}}
        return httpx.Response(400, json=error, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    thinking_guard.install()
    body = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": [think("a", SIG[:-4]), TEXT]},
        {"role": "user", "content": "go"},
    ]
    with pytest.raises(Exception, match="Invalid `signature`"):
        await litellm.anthropic_messages(
            model="anthropic/claude-opus-5-6",
            messages=body,
            max_tokens=4000,
            thinking={"type": "adaptive"},
            stream=stream,
            api_key="k",
        )
    assert len(sent) == 1 and sent[0]["messages"][1]["content"][0] == think("a", SIG[:-4])


def test_server_tools_sent_as_an_input_item_count():
    thinking_guard.note_request({"input": [{"type": "additional_tools", "tools": [WEB]}]})
    assert thinking_guard._server_tools.get()
    thinking_guard.note_request({"input": [{"type": "additional_tools", "tools": [F]}], "tools": [F]})
    assert not thinking_guard._server_tools.get()
