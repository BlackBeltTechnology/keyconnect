"""Faux round-trip scenarios and the case runner shared by the matrix, the generator and LiteLLM's cases.

A scenario is a list of turns; each turn holds a faux spec (`faux_script.mjs` turns it into a pi-ai AssistantMessage
with pi-ai's faux helpers), what pi sends next (`then`: tool results or a user message) and a fault (`cut`, `error`,
`429`, `529`). `expect` is `ok`, `error` (pi must report an error, never a complete reply) or `unrepresentable`
(native dialect: passed through; any other: the documented `keyconnect_unrepresentable_item` error)."""

import base64
import hashlib
import json
import os
import pathlib
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any

import faux
from faux_world import FAKE_HOST
from kcstack import FAKE, PROXY

HERE = pathlib.Path(__file__).parent
BASES = {"anthropic-messages": PROXY, "openai-responses": f"{PROXY}/v1", "openai-completions": f"{PROXY}/v1"}


def wire_for(family: str, dialect: str) -> str:
    """The upstream wire LiteLLM uses for a family's deployment and pi's dialect (checked on every turn)."""
    if family in ("claude", "glm"):
        return "anthropic"
    if family == "gemini":
        return "gemini"
    if family == "deepseek":
        return "anthropic" if dialect == "anthropic-messages" else "chat"
    return "chat" if dialect == "openai-completions" else "responses"


def native(wire: str, dialect: str) -> bool:
    return (wire, dialect) in (("anthropic", "anthropic-messages"), ("responses", "openai-responses"))


def sig(tag: str, n: int) -> str:
    """A signature shaped like Anthropic's (base64 with `+`, `/`, `=`), unique per case and block."""
    raw = hashlib.sha256(f"{tag}/{n}".encode()).digest() * 3
    return "EqQBCkgIBhABGAIiQ" + base64.b64encode(raw).decode() + "/+=="


RAW_ITEM = {  # an item each wire can send that no other dialect has a form for
    "name": {"anthropic": "mcp_tool_use", "responses": "image_generation_call", "gemini": "executableCode"},
    "anthropic": {"type": "mcp_tool_use", "id": "mcptoolu_1", "name": "search", "server_name": "faux", "input": {}},
    "responses": {"type": "image_generation_call", "id": "ig_1", "status": "completed", "result": "aGVsbG8="},
    "gemini": {"executableCode": {"language": "PYTHON", "code": "print(1)"}},
}

UNICODE_ARGS = {
    "q": "naïve café ✓ 漢字 עברית 🦀👩‍💻",
    "esc": 'line\nbreak\ttab "quote" \\ back / slash',
    "nested": {"list": [1, 2.5, -3, None, True, False, {"k": "v"}], "empty": {}, "emptyList": []},
    "zero_width": "a\u200bb\u2028c",
}


@dataclass
class Turn:
    spec: dict  # faux_script.mjs spec
    then: dict | None = None
    fault: str | None = None  # cut | error | 429 | 529


@dataclass
class Scenario:
    name: str
    turns: list[Turn]
    expect: str = "ok"
    needs: set[str] = field(default_factory=set)  # wires that can express it (empty: any)
    raw: bool = False  # last turn ends with RAW_ITEM


def _think(tag: str, n: int, text: str) -> list:
    return ["thinking", text, {"signature": sig(tag, n)}]


def _call(n: int, name: str = "lookup", args: Any = None) -> list:
    return ["toolCall", name, {"q": f"q{n}"} if args is None else args, f"call_{n}"]


def scenarios(tag: str) -> list[Scenario]:
    """Every matrix scenario; `tag` makes signatures unique per case."""
    t = lambda *b, **kw: {"blocks": list(b), **kw}  # noqa: E731
    tools = {"toolResults": ["result one ✓", "result two", "result three"]}
    multi = [
        Turn(t(_think(tag, k, f"step {k}: look up part {k}."), _call(k)), then={"toolResults": [f"part {k} = {k * 7}"]})
        for k in range(4)
    ]
    return [
        Scenario("text", [Turn(t(["text", "Hello from the faux model."]))]),
        Scenario("two_texts", [Turn(t(["text", "First paragraph."], ["text", "Second paragraph."]))]),
        Scenario("thinking", [Turn(t(_think(tag, 0, "Let me think about it."), ["text", "The answer is 42."]))]),
        Scenario(
            "three_thinking_tool",
            [
                Turn(t(*[_think(tag, k, f"thought {k}") for k in range(3)], _call(0)), then=tools),
                Turn(t(["text", "done"])),
            ],
        ),
        Scenario("empty_thinking", [Turn(t(_think(tag, 0, ""), ["text", "Answer without visible thinking."]))]),
        Scenario(
            "long_thinking", [Turn(t(_think(tag, 0, "reasoning " * 6000), ["text", "Long thought, short answer."]))]
        ),
        Scenario(
            "redacted_thinking",
            [Turn(t(["thinking", "", {"signature": sig(tag, 9), "redacted": True}], ["text", "Redacted before me."]))],
            needs={"anthropic", "responses"},
        ),
        Scenario(
            "redacted_tool_replay",
            [
                Turn(
                    t(
                        ["thinking", "", {"signature": sig(tag, 9), "redacted": True}],
                        _think(tag, 1, "and plain"),
                        _call(0),
                    ),
                    then=tools,
                ),
                Turn(t(["text", "after redacted"])),
            ],
            needs={"anthropic", "responses"},
        ),
        Scenario(
            "tool",
            [
                Turn(t(["text", "Calling the tool."], _call(0)), then=tools),
                Turn(t(["text", "Tool said: result one ✓"])),
            ],
        ),
        Scenario(
            "parallel_tools",
            [Turn(t(_call(0), _call(1, "fetch"), _call(2, "store")), then=tools), Turn(t(["text", "all three done"]))],
        ),
        Scenario(
            "unicode_args",
            [Turn(t(_call(0, "lookup", UNICODE_ARGS)), then=tools), Turn(t(["text", "unicode ok ✓ 🦀"]))],
        ),
        Scenario(
            "huge_args",
            [Turn(t(_call(0, "store", {"blob": "x" * 200_000, "n": 1})), then=tools), Turn(t(["text", "stored"]))],
        ),
        Scenario("length", [Turn(t(["text", "This answer was cut at the token lim"], stopReason="length"))]),
        Scenario(
            "multiturn_2",
            [
                Turn(t(_think(tag, 0, "first I look it up"), _call(0)), then=tools),
                Turn(t(_think(tag, 1, "now I answer"), ["text", "It is result one ✓."])),
            ],
        ),
        Scenario("multiturn_5", [*multi, Turn(t(_think(tag, 9, "sum the parts"), ["text", "Total: 42."]))]),
        Scenario(
            "multiturn_parallel",
            [
                Turn(t(_think(tag, 0, "two calls at once"), _call(0), _call(1, "fetch")), then=tools),
                Turn(t(["text", "both answered"]), then={"user": "And once more?"}),
                Turn(t(_think(tag, 2, "again"), ["text", "Once more: done."])),
            ],
        ),
        Scenario(
            "stream_cut",
            [Turn(t(["text", "complete first block"], ["text", "cut in the mid" + "dle " * 3000]), fault="cut")],
            expect="error",
        ),
        Scenario(
            "error_midstream", [Turn(t(["text", "first block"], ["text", "never sent"]), fault="error")], expect="error"
        ),
        Scenario(
            "failover_429",
            [Turn(t(_think(tag, 0, "on the second account"), ["text", "served after 429"]), fault="429")],
        ),
        Scenario(
            "failover_529",
            [Turn(t(_think(tag, 0, "on the second account"), ["text", "served after 529"]), fault="529")],
        ),
        Scenario(
            "unrepresentable",
            [Turn(t(["text", "before the item"]))],
            expect="unrepresentable",
            raw=True,
            needs={"anthropic", "responses", "gemini"},
        ),
    ]


NONSTREAM = (
    "text",
    "thinking",
    "three_thinking_tool",
    "redacted_thinking",
    "parallel_tools",
    "unicode_args",
    "length",
    "unrepresentable",
)


@dataclass
class Case:
    id: str
    family: str
    dialect: str
    mode: str  # stream | nonstream
    scenario: Scenario
    reasoning: bool = True  # pi's model.reasoning (False: pi sends `system`, not `developer`)
    raw_body: dict | None = None  # non-streamed first answer sent as-is (LiteLLM's own provider cases, E5003)

    @property
    def wire(self) -> str:
        return wire_for(self.family, self.dialect)


# Product bugs found by this suite (docs/build-log/faux-suite.md), not fixed yet: the cases are strict xfails, so a
# fix turns them into XPASS, which fails the run until the entry is removed. The invariant is unchanged.
BUGS = {
    "GEM-1": "pi's `developer` system message -> LiteLLM 500 'Invalid Message passed in' for Gemini (no upstream call)",
    "GEM-2": "Gemini thought parts with their own signatures merged into one thinking block on /v1/messages; "
    "all but the last signature dropped",
    "GEM-3": "replayed Gemini thought signature not sent back on its part; fabricated "
    "`skip_thought_signature_validator` signature put on the functionCall part",
    "GEM-4": "Code Assist stream: provider error event and a stream cut without finishReason reach pi as complete "
    "replies (gemini_code_assist.astreaming)",
    "GEM-5": "Gemini over /v1/responses: 429/529 on account A not failed over to account B",
}


# what each bug looks like in `evaluate`'s problems: a known-bug case fails as KnownBug only when one problem shows
# its bug; any other difference fails the test outright (strict xfail with `raises=KnownBug`)
BUG_SIGNS = {
    "GEM-1": "Invalid Message passed in - {'role': 'developer'",
    "GEM-2": "signature: signature missing",
    "GEM-3": "upstream signature missing",
    "GEM-4": "reached pi as a complete reply",
    "GEM-5": "failover: 1 upstream request",
}


class KnownBug(AssertionError):
    pass


def xfail(case: Case):
    """The strict xfail mark for a case that runs into an open bug (or None)."""
    import pytest

    bug = known_bug(case)
    return pytest.mark.xfail(strict=True, raises=KnownBug, reason=f"{bug}: {BUGS[bug]}") if bug else None


def assert_case(case: Case, problems: list[str]) -> None:
    """Fails on any problem; a known bug's own problem fails as KnownBug (its strict xfail)."""
    if not problems:
        return
    text = "\n".join([f"{case.id} ({case.wire} wire):", *problems])
    bug = known_bug(case)
    if bug and any(BUG_SIGNS[bug] in p for p in problems):
        raise KnownBug(f"{bug}: {text}")
    raise AssertionError(text)


def _signed(spec: dict) -> int:
    return sum(1 for b in spec["blocks"] if b[0] == "thinking" and (b[2] if len(b) > 2 else {}).get("signature"))


def known_bug(case: Case) -> str | None:
    """The open bug id a case runs into first, if any."""
    if case.family != "gemini":
        return None
    turns = case.scenario.turns
    if case.dialect != "anthropic-messages" and case.reasoning:
        return "GEM-1"
    if any(t.fault in ("cut", "error") for t in turns) and case.mode == "stream":
        return "GEM-4"
    if case.dialect == "openai-responses" and any(t.fault in ("429", "529") for t in turns):
        return "GEM-5"
    if case.mode != "stream":
        return None
    if case.dialect == "anthropic-messages" and any(_signed(t.spec) > 1 for t in turns):
        return "GEM-2"
    if case.dialect != "openai-completions" and any(_signed(t.spec) for t in turns[:-1]):
        return "GEM-3"
    return None


def applicable(s: Scenario, family: str, dialect: str, mode: str) -> bool:
    w = wire_for(family, dialect)
    if s.needs and w not in s.needs:
        return False
    return mode == "stream" or (s.name in NONSTREAM and len(s.turns) <= 2)


def make_scripts(specs: list[dict]) -> list[dict]:
    """Faux specs -> pi-ai AssistantMessages (pi-ai's own faux helpers)."""
    out = subprocess.run(
        ["node", str(HERE / "faux_script.mjs")],
        input=json.dumps({"scripts": specs}),
        capture_output=True,
        text=True,
        check=False,
        cwd=HERE,
        timeout=60,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def options(dialect: str) -> dict:
    if dialect == "anthropic-messages":
        return {"thinkingEnabled": True, "thinkingBudgetTokens": 2048}
    if dialect == "openai-responses":
        return {"reasoningEffort": "low"}
    return {}


ERRORS = {
    "429": {"type": "error", "error": {"type": "rate_limit_error", "message": "faux 429: rate limited"}},
    "529": {"type": "error", "error": {"type": "overloaded_error", "message": "faux 529: overloaded"}},
}


def driver_case(case: Case, scripts: list[dict], fam) -> dict:
    """The pi_batch.mjs input for one case: per turn the fake's rules (script rendered on the case's wire)."""
    turns = []
    for turn, script in zip(case.scenario.turns, scripts, strict=True):
        fault = turn.fault if turn.fault in ("cut", "error") else None
        ok = {"model": "*", "by_path": faux.render(script, case.wire, "faux-model", case.family, fault)}
        if case.raw_body is not None and not turns:
            # LiteLLM's fixtures are partial answers: fields they lack come from the rendered answer
            def raw(rendered: dict) -> dict:
                if case.wire == "gemini":
                    return {"response": {**rendered["response"], **case.raw_body}}
                return {**rendered, **case.raw_body}

            ok["by_path"] = {p: {**r, "body": raw(r["body"])} for p, r in ok["by_path"].items()}
        if turn.fault in ("429", "529"):
            fail = {"status": int(turn.fault), "body": ERRORS[turn.fault]}
            rules = [{"model": "*", "queue": [fail, {"by_path": ok["by_path"]}]}]
        else:
            rules = [ok]
        turns.append({"rules": rules, "then": turn.then})
    tools = sorted({b["name"] for s in scripts for b in s["content"] if b["type"] == "toolCall"})
    schema = {"type": "object", "properties": {}, "additionalProperties": True}
    context = {
        "systemPrompt": f"Be exact. case {case.id} ✓",
        "messages": [{"role": "user", "content": f"Run faux case {case.id}.", "timestamp": 0}],
        "tools": [{"name": n, "description": f"Tool {n}.", "parameters": schema} for n in tools],
    }
    return {
        "id": case.id,
        "api": case.dialect,
        "baseUrl": BASES[case.dialect],
        "apiKey": fam.key,
        "modelId": fam.model,
        "reasoning": case.reasoning,
        "options": options(case.dialect) if case.reasoning else {},
        "mode": case.mode,
        "context": context,
        "turns": turns,
    }


def with_raw(script: dict) -> dict:
    return {**script, "content": [*script["content"], {"type": "raw", "raw": RAW_ITEM}]}


def run_batch(driver_cases: list[dict], timeout: float = 1800) -> dict[str, dict]:
    """Runs the cases through pi-ai (one node process); results by case id."""
    with tempfile.TemporaryDirectory() as tmp:
        results = pathlib.Path(tmp) / "results.jsonl"
        out = subprocess.run(
            ["node", str(HERE / "pi_batch.mjs")],
            input=json.dumps({"fake": FAKE, "out": str(results), "cases": driver_cases, "timeoutMs": 60000}),
            capture_output=True,
            text=True,
            check=False,
            cwd=HERE,
            timeout=timeout,
        )
        lines = [x for x in results.read_text().split("\n") if x] if results.exists() else []  # not splitlines: U+2028
    got = {r["id"]: r for r in map(json.loads, lines)}
    if out.returncode != 0:
        crash = f"pi_batch.mjs exited {out.returncode}: {out.stderr[-4000:]}"
        got.update({c["id"]: {"id": c["id"], "turns": [], "crash": crash} for c in driver_cases if c["id"] not in got})
    return got


def full() -> bool:
    return os.environ.get("KC_FAUX_FULL") == "1"


# ---------------------------------------------------------------- evaluation

UNREPRESENTABLE = "keyconnect_unrepresentable_item"


def sent_skips(dialect: str, wire: str) -> dict[str, str]:
    """Atom kinds pi sends that a documented limit keeps from the provider."""
    if dialect == "openai-completions" and wire == "anthropic":
        return {
            "thinking": "Claude needs signed `thinking_blocks`; pi's chat replay has only `reasoning_content` "
            "(spec: Chat completions as a documented fallback)"
        }
    return {}


def held_signatures(script: dict, case: Case) -> list[str]:
    """Signatures (and redacted data) pi holds after receiving `script`, in block order."""
    if case.wire == "chat" or (case.dialect, "signature") in faux.CARRIAGE:
        return []
    return [b["thinkingSignature"] for b in script["content"] if b["type"] == "thinking" and b.get("thinkingSignature")]


def follow(context: dict, message: dict, then: dict | None) -> None:
    """pi_batch.mjs `followUp`: what pi sends after a reply."""
    context["messages"].append(message)
    if not then:
        return
    if then.get("toolResults"):
        calls = [c for c in message["content"] if c["type"] == "toolCall"]
        for n, c in enumerate(calls):
            text = then["toolResults"][n] if n < len(then["toolResults"]) else f"result {n}"
            context["messages"].append(
                {
                    "role": "toolResult",
                    "toolCallId": c["id"],
                    "toolName": c["name"],
                    "content": [{"type": "text", "text": text}],
                    "isError": False,
                    "timestamp": 0,
                }
            )
    if then.get("user"):
        context["messages"].append({"role": "user", "content": then["user"], "timestamp": 0})


def _host_guard(upstream: list[dict], wire: str) -> list[str]:
    problems = []
    for u in upstream:
        host = (u.get("headers") or {}).get("host", "")
        if host != FAKE_HOST:
            problems.append(f"request to a host other than the fake: {host} {u['path']}")
        if u["body"] is not None and u["path"] not in faux.PATHS[wire]:
            problems.append(f"upstream path {u['path']} is not the {wire} wire this case expects")
    return problems


def evaluate(case: Case, scripts: list[dict], result: dict, driver: dict) -> list[str]:
    """Every difference between what one side sent and the other received, for one case."""
    if result.get("crash"):
        return [f"driver crash: {result['crash'][:2000]}"]
    problems: list[str] = []
    s = case.scenario
    context = json.loads(json.dumps(driver["context"]))
    held: list[str] = []
    for k, (turn, script) in enumerate(zip(s.turns, scripts, strict=True)):
        if k >= len(result["turns"]):
            problems.append(f"turn {k}: not reached")
            break
        rec = result["turns"][k]
        problems += [f"turn {k}: {p}" for p in _host_guard(rec["upstream"], case.wire)]
        # inference requests; GETs are the stack's own probes of the fake (model lists), host-checked above
        upstream = [u for u in rec["upstream"] if u["body"] is not None]
        if not upstream:
            said = (rec.get("message") or {}).get("errorMessage") or rec.get("error") or ""
            problems.append(f"turn {k}: the fake received no request (answer not from the fake provider): {said[:600]}")
        wire_text = "".join(c.get("text") or "" for c in rec["client"])
        expected = faux.provider_view(script, case.wire, case.family)
        last = k == len(s.turns) - 1
        if case.mode == "nonstream":
            problems += [f"turn {k}: {p}" for p in _nonstream(case, expected, rec, last)]
            break
        msg = rec["message"]
        if msg is None:
            problems.append(f"turn {k}: pi raised {rec['error']}")
            break
        if k:  # what pi sent this turn reached the provider
            atoms = faux.history_atoms(context, held)
            for u in upstream if turn.fault not in ("429", "529") else upstream[-1:]:
                problems += [
                    f"turn {k}: {p}" for p in faux.check_sent(atoms, u["body"], sent_skips(case.dialect, case.wire))
                ]
        if turn.fault in ("429", "529"):
            problems += [f"turn {k}: {p}" for p in _failover(upstream)]
        if s.expect == "error" and last:
            if msg["stopReason"] != "error":
                problems.append(
                    f"turn {k}: fault {turn.fault} reached pi as a complete reply "
                    f"({msg['stopReason']}): {_content(msg)}"
                )
            elif turn.fault == "error" and faux.FAULT_MESSAGE not in (msg.get("errorMessage") or ""):
                problems.append(f"turn {k}: provider's error message not passed to pi: {msg.get('errorMessage')}")
            break
        if s.expect == "unrepresentable" and last:
            item = RAW_ITEM["name"][case.wire]
            if native(case.wire, case.dialect):
                if item not in wire_text:
                    problems.append(f"turn {k}: {item} missing from the native answer to pi")
            else:
                err = msg.get("errorMessage") or ""
                if msg["stopReason"] != "error" or (UNREPRESENTABLE not in err and item not in err):
                    problems.append(
                        f"turn {k}: {item} has no form in {case.dialect}; expected the documented "
                        f"{UNREPRESENTABLE} error, pi got {msg['stopReason']}: {err[:300] or _content(msg)}"
                    )
                break
        if msg["stopReason"] == "error":
            problems.append(f"turn {k}: pi got an error: {(msg.get('errorMessage') or '')[:600]}")
            break
        problems += [f"turn {k}: {p}" for p in faux.check_received(expected, msg, case.dialect, wire_text)]
        held += held_signatures(script, case)
        follow(context, msg, turn.then)
    return problems


def _content(msg: dict) -> str:
    return faux._short(msg.get("content"), 200)


def _failover(upstream: list[dict]) -> list[str]:
    if len(upstream) < 2:
        return [f"failover: {len(upstream)} upstream request(s), expected the failed one and a second account"]
    first, last = upstream[0], upstream[-1]
    problems = []
    if first["body"].get("model") == last["body"].get("model"):
        problems.append(f"failover: both requests went to {first['body'].get('model')}")
    strip = lambda b: {k: v for k, v in b.items() if k != "model"}  # noqa: E731
    if strip(first["body"]) != strip(last["body"]):
        problems.append("failover: the second account got a different body than the first")
    return problems


def _nonstream(case: Case, expected: faux.View, rec: dict, last: bool) -> list[str]:
    sent = [c for c in rec["client"] if c.get("sent")]
    if not sent:
        return [f"pi made no request: {rec.get('error') or rec.get('message')}"]
    c = sent[-1]
    text = c.get("text") or ""
    if case.scenario.expect == "unrepresentable" and not native(case.wire, case.dialect):
        if c["status"] != 502 or UNREPRESENTABLE not in text:
            return [f"expected HTTP 502 {UNREPRESENTABLE}, got {c['status']}: {text[:300]}"]
        return []
    if c["status"] != 200:
        return [f"HTTP {c['status']}: {text[:600]}"]
    answer = json.loads(text)
    problems = []
    if case.scenario.raw:
        item = RAW_ITEM["name"][case.wire]
        if item not in text:
            problems.append(f"{item} missing from the native answer")
    got = faux.client_view(case.dialect, answer)
    return problems + faux.compare(expected, got, text, None, text)


# ---------------------------------------------------------------- plugin-level subset (E5004)

PLUGIN_FIXTURE = HERE.parents[1] / "server/plugin/tests/unit/fixtures/faux_scripts.json"


def plugin_fixture() -> dict:
    """The first turn of every fault-free matrix scenario as pi-ai built it, for the in-process L1 round trip
    (`server/plugin/tests/unit/test_faux_roundtrip.py` has no node): `KC_FAUX_WRITE=1` rewrites it."""
    # huge_args (200 kB) stays in the matrix only: the fixture is committed
    picked = [s for s in scenarios("l1") if not any(t.fault for t in s.turns) and s.name != "huge_args"]
    scripts = make_scripts([s.turns[0].spec for s in picked])
    out = []
    for s, script in zip(picked, scripts, strict=True):
        out.append(
            {"name": s.name, "needs": sorted(s.needs), "raw": s.raw, "script": with_raw(script) if s.raw else script}
        )
    return {"generated_by": "tests/conformance/faux_cases.py plugin_fixture()", "scenarios": out}
