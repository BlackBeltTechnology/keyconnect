"""LiteLLM's own provider cases at the pinned version (E5003): mocked Anthropic Messages, OpenAI Responses and Gemini
answers from LiteLLM's test suite, replayed by the fake provider through KeyConnect to pi-ai with the faux suite's
invariants (`test_faux_matrix.py`).

`python tests/conformance/litellm_cases.py --refresh` reads the pinned LiteLLM source tarball (GitHub tag of the
version `server/plugin/pyproject.toml` pins; downloaded once into `KC_LITELLM_SRC_CACHE`, default
`~/.cache/keyconnect/litellm-src`, never committed), finds every literal provider answer in `tests/**/*.py` whose
items pi's dialects can carry (text, thinking with signature, redacted thinking, tool calls) and writes the MIT
licensed subset with its attribution to `fixtures/litellm_cases.json`. Only that file is committed."""

import argparse
import ast
import hashlib
import io
import json
import os
import pathlib
import re
import sys
import tarfile
import urllib.request
import warnings

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parents[1]
FIXTURE = HERE / "fixtures/litellm_cases.json"
PER_KIND = 12  # answers kept per kind (smallest distinct shapes first)
ANTHROPIC_BLOCKS = {"text", "thinking", "redacted_thinking", "tool_use"}
RESPONSES_ITEMS = {"message", "reasoning", "function_call"}
GEMINI_KEYS = {"text", "thought", "thoughtSignature", "functionCall"}


def pinned_version() -> str:
    text = (ROOT / "server/plugin/pyproject.toml").read_text()
    m = re.search(r"litellm\[proxy\]==([\w.]+)", text)
    assert m, "litellm pin not found in server/plugin/pyproject.toml"
    return m.group(1)


def tarball(version: str) -> pathlib.Path:
    cache = pathlib.Path(os.environ.get("KC_LITELLM_SRC_CACHE", pathlib.Path.home() / ".cache/keyconnect/litellm-src"))
    path = cache / f"v{version}.tar.gz"
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        url = f"https://github.com/BerriAI/litellm/archive/refs/tags/v{version}.tar.gz"
        with urllib.request.urlopen(url, timeout=300) as r:
            path.write_bytes(r.read())
    return path


# ---------------------------------------------------------------- classification


def _anthropic(d: dict) -> bool:
    content = d.get("content")
    return (
        d.get("type") == "message"
        and d.get("role") == "assistant"
        and isinstance(content, list)
        and bool(content)
        and all(isinstance(b, dict) and b.get("type") in ANTHROPIC_BLOCKS for b in content)
        and all(isinstance(b.get("text"), str) for b in content if b["type"] == "text")
        and "stop_reason" in d
    )


def _responses(d: dict) -> bool:
    output = d.get("output")
    if (
        not isinstance(d.get("usage", {}), dict)
        or d.get("object") != "response"
        or not isinstance(output, list)
        or not output
    ):
        return False
    for item in output:
        if not isinstance(item, dict) or item.get("type") not in RESPONSES_ITEMS:
            return False
        if item["type"] == "message" and not all(
            isinstance(c, dict) and c.get("type") == "output_text" and isinstance(c.get("text"), str)
            for c in item.get("content") or [None]
        ):
            return False
    return True


def _gemini(d: dict) -> bool:
    cands = d.get("candidates")
    if not isinstance(cands, list) or len(cands) != 1 or not isinstance(cands[0], dict):
        return False
    content = cands[0].get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    return (
        isinstance(parts, list)
        and bool(parts)
        and all(isinstance(p, dict) and p and set(p) <= GEMINI_KEYS for p in parts)
        and all(isinstance(p.get("text", ""), str) for p in parts)
        and all(isinstance(p.get("functionCall", {}), dict) for p in parts)
        and all(isinstance(p.get("functionCall", {}).get("args", {}), dict) for p in parts)
    )


KINDS = {"anthropic": _anthropic, "responses": _responses, "gemini": _gemini}


def _literals(source: str):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            try:
                value = ast.literal_eval(node)
            except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                continue
            yield node.lineno, value


def extract(version: str) -> list[dict]:
    """Every distinct literal provider answer in LiteLLM's tests at `version`, smallest first, `PER_KIND` per kind."""
    found: dict[str, dict[str, dict]] = {k: {} for k in KINDS}
    with tarfile.open(tarball(version)) as tar:
        for member in tar:
            if not (member.isfile() and "/tests/" in member.name and member.name.endswith(".py")):
                continue
            raw = tar.extractfile(member)
            source = io.TextIOWrapper(raw, encoding="utf-8", errors="replace").read() if raw else ""
            if not re.search(r"candidates|\"message\"|'message'|\"response\"|'response'", source):
                continue
            for line, value in _literals(source):
                for kind, test in KINDS.items():
                    if isinstance(value, dict) and test(value):
                        key = json.dumps(value, sort_keys=True)
                        origin = f"{member.name.split('/', 1)[1]}:{line}"
                        found[kind].setdefault(key, {"kind": kind, "origin": origin, "answer": value})
    out = []
    for cases in found.values():
        # one answer per shape (block kinds in order, signed or not), richest shapes first, then the smallest answer
        by_shape: dict[tuple, tuple[str, dict]] = {}
        for key, c in sorted(cases.items(), key=lambda kv: (len(kv[0]), kv[0])):
            if spec(c)["blocks"]:
                by_shape.setdefault(shape(c), (key, c))
        ranked = sorted(by_shape.items(), key=lambda kv: (-sum(k != "text" for k in kv[0]), len(kv[1][0]), kv[1][0]))
        out += [c for _, (_, c) in ranked[:PER_KIND]]
    return out


def shape(case: dict) -> tuple[str, ...]:
    return tuple(b[0] + ("+sig" if len(b) > 2 and b[2].get("signature") else "") for b in spec(case)["blocks"])


def license_text(version: str) -> str:
    with tarfile.open(tarball(version)) as tar:
        member = next(m for m in tar if m.name.endswith("/LICENSE") and m.name.count("/") == 1)
        raw = tar.extractfile(member)
        text = raw.read().decode() if raw else ""
    return text[text.index("MIT License") :] if "MIT License" in text else text


def refresh() -> int:
    version = pinned_version()
    cases = extract(version)
    data = {
        "source": f"BerriAI/litellm v{version} tests (https://github.com/BerriAI/litellm/tree/v{version}/tests)",
        "attribution": "Provider answers copied from LiteLLM's test suite, outside its enterprise/ directory, "
        "under the MIT License below; `origin` names the file and line of each.",
        "license": license_text(version),
        "cases": cases,
    }
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    counts = {k: sum(1 for c in cases if c["kind"] == k) for k in KINDS}
    print(f"{FIXTURE.relative_to(ROOT)}: {counts}")
    return 0


# ---------------------------------------------------------------- answer -> faux spec


def spec(case: dict) -> dict:
    """The fixture answer as a faux spec (same blocks, signatures, args, stop reason and usage)."""
    a, kind = case["answer"], case["kind"]
    blocks: list[list] = []
    stop = "stop"
    usage = {"input": 12, "output": 7}
    if kind == "anthropic":
        for b in a["content"]:
            if b["type"] == "text":
                blocks.append(["text", b["text"]])
            elif b["type"] == "thinking":
                blocks.append(["thinking", b.get("thinking") or "", {"signature": b.get("signature") or ""}])
            elif b["type"] == "redacted_thinking":
                blocks.append(["thinking", "", {"signature": b["data"], "redacted": True}])
            else:
                blocks.append(["toolCall", b["name"], b.get("input") or {}, b["id"]])
        stop = {"max_tokens": "length", "tool_use": "toolUse"}.get(answer(case)["stop_reason"] or "", "stop")
        usage = _usage(a, "usage", "input_tokens", "output_tokens")
    elif kind == "responses":
        for item in a["output"]:
            if item["type"] == "message":
                blocks += [["text", c["text"]] for c in item["content"]]
            elif item["type"] == "reasoning":
                text = "".join(s.get("text", "") for s in item.get("summary") or [])
                blocks.append(["thinking", text, {"signature": item.get("encrypted_content") or ""}])
            else:
                blocks.append(["toolCall", item["name"], json.loads(item.get("arguments") or "{}"), item["call_id"]])
        usage = _usage(a, "usage", "input_tokens", "output_tokens")
    else:
        cand = a["candidates"][0]
        for n, p in enumerate(cand["content"]["parts"]):
            if p.get("thought"):
                blocks.append(["thinking", p.get("text", ""), {"signature": p.get("thoughtSignature") or ""}])
            elif "functionCall" in p:
                fc = p["functionCall"]
                blocks.append(["toolCall", fc["name"], fc.get("args") or {}, f"call_{n}"])
            elif "text" in p:
                blocks.append(["text", p["text"]])
        stop = {"MAX_TOKENS": "length"}.get(cand.get("finishReason") or "", "stop")
        usage = _usage(a, "usageMetadata", "promptTokenCount", "candidatesTokenCount")
        usage["output"] += (a.get("usageMetadata") or {}).get("thoughtsTokenCount", 0)  # Gemini bills thoughts
    blocks = [b for b in blocks if b[0] != "text" or b[1]]  # an empty text part carries nothing
    # a signature-less thinking block: pi has nothing to replay; keep the text, drop the empty signature
    blocks = [b[:2] + ([b[2]] if b[2].get("signature") else []) if b[0] == "thinking" else b for b in blocks]
    has_call = any(b[0] == "toolCall" for b in blocks)
    out = {"blocks": blocks, "usage": usage}
    if kind == "anthropic":  # the answer's own stop reason (a tool call may end with `end_turn`)
        out["stopReason"] = stop
    elif stop == "length" or has_call:
        out["stopReason"] = "toolUse" if has_call else "length"
    return out


def _usage(a: dict, key: str, inp: str, out: str) -> dict:
    """The answer's token counts; a missing field is 0 when the answer has a usage object, else the rendered
    default (the fake fills absent fields from the rendered answer)."""
    u = a.get(key)
    if not isinstance(u, dict):
        return {"input": 12, "output": 7}
    return {"input": u.get(inp, 0), "output": u.get(out, 0)}


def answer(case: dict) -> dict:
    """The answer the fake sends. Normalized: an Anthropic answer with a tool call that says `end_turn` (a test
    stub, Claude stops a tool call with `tool_use`) says `tool_use`."""
    a = case["answer"]
    if case["kind"] == "anthropic" and any(b["type"] == "tool_use" for b in a["content"]):
        return {**a, "stop_reason": "tool_use"}
    return a


def load() -> list[dict]:
    """The committed cases pi can receive whole: at least one text or tool call (an answer with neither is refused
    loudly by the empty-output guard, spike 2.14 "an upstream 200 with no output items becomes an error")."""
    if not FIXTURE.exists():
        return []
    return [
        c
        for c in json.loads(FIXTURE.read_text())["cases"]
        if any(b[0] in ("text", "toolCall") for b in spec(c)["blocks"])
    ]


def case_id(case: dict) -> str:
    return f"{case['kind']}-{hashlib.sha256(json.dumps(case['answer'], sort_keys=True).encode()).hexdigest()[:8]}"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--refresh", action="store_true", help="re-extract fixtures/litellm_cases.json")
    if not p.parse_args().refresh:
        p.print_help()
        sys.exit(2)
    sys.exit(refresh())
